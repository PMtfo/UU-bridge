#!/usr/bin/env python3
"""pi RPC 的 TCP/stdio 生命周期桥。

每条 TCP 连接对应一个独立的 ``pi --mode rpc --no-session`` 进程。bridge
只做字节转发和生命周期管理，不解析或记录任务正文。它绑定 loopback，外部
可达性由 UU 的端口映射提供。
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
from typing import Optional


HOST = os.environ.get("PI_BRIDGE_HOST", "127.0.0.1")
PORT = int(os.environ.get("PI_BRIDGE_PORT", "7007"))
PI_BIN = os.environ.get("PI_BIN") or shutil.which("pi") or os.path.expanduser("~/.pi/npm/bin/pi")
PI_CWD = os.environ.get("PI_BRIDGE_CWD", os.getcwd())
MAX_CONNECTIONS = int(os.environ.get("PI_BRIDGE_MAX_CONNECTIONS", "2"))
EMPTY_TIMEOUT = float(os.environ.get("PI_BRIDGE_EMPTY_TIMEOUT", "15"))
DRAIN_TIMEOUT = float(os.environ.get("PI_BRIDGE_DRAIN_TIMEOUT", "10"))
WRITE_TIMEOUT = float(os.environ.get("PI_BRIDGE_WRITE_TIMEOUT", "10"))
TERMINATE_TIMEOUT = float(os.environ.get("PI_BRIDGE_TERMINATE_TIMEOUT", "3"))
PI_STDERR_LOG = os.environ.get("PI_BRIDGE_PI_STDERR", "/tmp/pi-bridge-pi.stderr.log")
PI_STDERR_MAX_BYTES = int(os.environ.get("PI_BRIDGE_PI_STDERR_MAX_BYTES", str(1024 * 1024)))

if MAX_CONNECTIONS < 1:
    raise ValueError("PI_BRIDGE_MAX_CONNECTIONS must be >= 1")

STOP = threading.Event()
SLOTS = threading.BoundedSemaphore(MAX_CONNECTIONS)
STATE_LOCK = threading.Lock()
ACTIVE: dict[str, socket.socket] = {}
THREADS: set[threading.Thread] = set()
PI_LOG_LOCK = threading.Lock()


def log(message: str, *, error: bool = False) -> None:
    print(f"[pi-bridge] {message}", file=sys.stderr if error else sys.stdout, flush=True)


def _json_error(code: str, message: str) -> bytes:
    return (json.dumps({"type": "error", "code": code, "message": message}, ensure_ascii=False) + "\n").encode("utf-8")


def send_error(conn: socket.socket, code: str, message: str) -> None:
    try:
        conn.settimeout(WRITE_TIMEOUT)
        conn.sendall(_json_error(code, message))
    except OSError:
        pass


def prepare_pi_log() -> None:
    """启动时滚动一次，运行期间不允许文件无限增长。"""
    parent = os.path.dirname(PI_STDERR_LOG)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with PI_LOG_LOCK:
        try:
            try:
                current_size = os.path.getsize(PI_STDERR_LOG)
            except FileNotFoundError:
                current_size = 0
            if current_size >= PI_STDERR_MAX_BYTES:
                rotated = PI_STDERR_LOG + ".1"
                try:
                    os.replace(PI_STDERR_LOG, rotated)
                except OSError:
                    pass
            with open(PI_STDERR_LOG, "ab"):
                pass
        except OSError as exc:
            log(f"cannot prepare pi stderr log {PI_STDERR_LOG}: {exc!r}", error=True)


def write_pi_stderr(conn_id: str, data: bytes) -> None:
    if not data:
        return
    prefix = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{conn_id}] ".encode("utf-8")
    with PI_LOG_LOCK:
        try:
            current = os.path.getsize(PI_STDERR_LOG)
            if current >= PI_STDERR_MAX_BYTES:
                return
            room = PI_STDERR_MAX_BYTES - current
            payload = prefix + data
            if len(payload) > room:
                payload = payload[:room]
            with open(PI_STDERR_LOG, "ab", buffering=0) as handle:
                handle.write(payload)
        except OSError as exc:
            log(f"pi stderr write failed conn={conn_id}: {exc!r}", error=True)


def process_group_signal(proc: subprocess.Popen[bytes], sig: int) -> None:
    try:
        os.killpg(os.getpgid(proc.pid), sig)
    except ProcessLookupError:
        pass
    except OSError as exc:
        log(f"kill process group failed pid={proc.pid} signal={sig}: {exc!r}", error=True)


def stop_process(proc: Optional[subprocess.Popen[bytes]], conn_id: str) -> Optional[int]:
    if proc is None:
        return None
    code = proc.poll()
    if code is None:
        process_group_signal(proc, signal.SIGTERM)
        try:
            code = proc.wait(timeout=TERMINATE_TIMEOUT)
        except subprocess.TimeoutExpired:
            log(f"pid={proc.pid} did not stop after {TERMINATE_TIMEOUT:g}s; SIGKILL group conn={conn_id}", error=True)
            process_group_signal(proc, signal.SIGKILL)
            try:
                code = proc.wait(timeout=TERMINATE_TIMEOUT)
            except subprocess.TimeoutExpired:
                log(f"pid={proc.pid} still not reaped conn={conn_id}", error=True)
                code = proc.poll()
    else:
        # 即使子进程已经退出也再次 wait，确保不留下 zombie。
        try:
            code = proc.wait(timeout=TERMINATE_TIMEOUT)
        except subprocess.TimeoutExpired:
            code = proc.poll()
    return code


def _mark_active(conn_id: str, conn: socket.socket) -> None:
    with STATE_LOCK:
        ACTIVE[conn_id] = conn


def _unmark_active(conn_id: str) -> None:
    with STATE_LOCK:
        ACTIVE.pop(conn_id, None)


def _close_connection(conn: socket.socket) -> None:
    try:
        conn.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    try:
        conn.close()
    except OSError:
        pass


def bridge_connection(conn: socket.socket, addr: tuple[str, int], conn_id: str) -> None:
    """一个 TCP 连接 = 一个 pi RPC 会话。"""
    proc: Optional[subprocess.Popen[bytes]] = None
    stdin_p = None
    stdout_p = None
    stderr_p = None
    writer: Optional[socket.socket] = None
    t_in: Optional[threading.Thread] = None
    t_out: Optional[threading.Thread] = None
    t_err: Optional[threading.Thread] = None
    input_done = threading.Event()
    output_done = threading.Event()
    terminal_seen = threading.Event()
    metrics = {"tcp_in": 0, "tcp_out": 0, "pi_pid": None, "close": "unknown"}
    first_line = True

    def observe_terminal(data: bytes) -> None:
        try:
            event = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        # response 可能只是 get_state 或 prompt ACK，不代表整个会话已经
        # 结束。客户端半关闭写端时只能用 agent_end/agent_settled 触发提前
        # 收尾，否则会在 get_state response 后抢先切断后续 prompt 输出。
        if isinstance(event, dict) and event.get("type") in {"agent_end", "agent_settled"}:
            terminal_seen.set()

    try:
        log(f"connection id={conn_id} from={addr} active={len(ACTIVE)}")
        try:
            proc = subprocess.Popen(
                [PI_BIN, "--mode", "rpc", "--no-session"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=PI_CWD,
                start_new_session=True,
                bufsize=0,
            )
            stdin_p, stdout_p, stderr_p = proc.stdin, proc.stdout, proc.stderr
            metrics["pi_pid"] = proc.pid
            log(f"spawned id={conn_id} pid={proc.pid}")
        except Exception as exc:
            metrics["close"] = "spawn_failed"
            log(f"spawn failed id={conn_id} error={exc!r}", error=True)
            send_error(conn, "spawn_failed", "pi 子进程启动失败，请检查 PI_BIN、PATH 和依赖")
            return

        assert stdin_p is not None and stdout_p is not None and stderr_p is not None
        writer = conn.dup()
        writer.settimeout(WRITE_TIMEOUT)

        def tcp_to_pi() -> None:
            nonlocal first_line
            try:
                conn.settimeout(EMPTY_TIMEOUT)
                with conn.makefile("rb") as stream:
                    line = stream.readline()
                    if not line:
                        metrics["close"] = "empty_eof"
                        return
                    metrics["tcp_in"] += len(line)
                    stdin_p.write(line)
                    stdin_p.flush()
                    first_line = False
                    conn.settimeout(None)
                    for line in stream:
                        metrics["tcp_in"] += len(line)
                        stdin_p.write(line)
                        stdin_p.flush()
            except socket.timeout:
                metrics["close"] = "empty_timeout" if first_line else "tcp_read_timeout"
                log(f"input timeout id={conn_id} first_line={first_line}", error=True)
            except (BrokenPipeError, OSError, ValueError) as exc:
                if metrics["close"] == "unknown":
                    metrics["close"] = "tcp_to_pi_error"
                log(f"tcp->pi stopped id={conn_id} error={exc!r}", error=True)
            finally:
                try:
                    stdin_p.close()
                except OSError:
                    pass
                input_done.set()

        def pi_to_tcp() -> None:
            try:
                for line in stdout_p:
                    try:
                        writer.sendall(line)
                    except (BrokenPipeError, OSError, socket.timeout) as exc:
                        metrics["close"] = "tcp_write_error"
                        log(f"pi->tcp stopped id={conn_id} error={exc!r}", error=True)
                        break
                    metrics["tcp_out"] += len(line)
                    observe_terminal(line.rstrip(b"\r\n"))
            finally:
                output_done.set()

        def drain_pi_stderr() -> None:
            try:
                while True:
                    chunk = stderr_p.read(4096)
                    if not chunk:
                        break
                    write_pi_stderr(conn_id, chunk)
            except OSError as exc:
                log(f"pi stderr reader stopped id={conn_id} error={exc!r}", error=True)

        t_in = threading.Thread(target=tcp_to_pi, name=f"uu-in-{conn_id}", daemon=True)
        t_out = threading.Thread(target=pi_to_tcp, name=f"uu-out-{conn_id}", daemon=True)
        t_err = threading.Thread(target=drain_pi_stderr, name=f"uu-err-{conn_id}", daemon=True)
        t_in.start()
        t_out.start()
        t_err.start()

        process_exit_at: Optional[float] = None
        while not output_done.is_set():
            if input_done.is_set():
                if terminal_seen.is_set():
                    metrics["close"] = metrics["close"] if metrics["close"] != "unknown" else "client_half_close_after_terminal"
                    break
                if output_done.wait(timeout=DRAIN_TIMEOUT):
                    break
                metrics["close"] = "stdout_drain_timeout"
                log(f"stdout drain timeout id={conn_id} after={DRAIN_TIMEOUT:g}s", error=True)
                break
            if proc.poll() is not None and process_exit_at is None:
                process_exit_at = time.monotonic()
                log(f"pi exited id={conn_id} pid={proc.pid} code={proc.returncode}; waiting for stdout EOF")
            if process_exit_at is not None and time.monotonic() - process_exit_at > DRAIN_TIMEOUT:
                metrics["close"] = "stdout_eof_timeout"
                log(f"stdout EOF timeout id={conn_id} after={DRAIN_TIMEOUT:g}s", error=True)
                break
            time.sleep(0.05)
    finally:
        if metrics["close"] == "unknown":
            metrics["close"] = "server_stop" if STOP.is_set() else "closed"
        _close_connection(conn)
        if writer is not None:
            try:
                writer.close()
            except OSError:
                pass
        code = stop_process(proc, conn_id)
        for pipe in (stdin_p, stdout_p, stderr_p):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass
        for thread in (t_in, t_out, t_err):
            if thread is not None and thread.is_alive():
                thread.join(timeout=1)
        log(
            f"closed id={conn_id} pid={metrics['pi_pid']} exit={code} in={metrics['tcp_in']} out={metrics['tcp_out']} reason={metrics['close']}"
        )
        _unmark_active(conn_id)
        SLOTS.release()


def connection_wrapper(conn: socket.socket, addr: tuple[str, int], conn_id: str) -> None:
    try:
        bridge_connection(conn, addr, conn_id)
    finally:
        with STATE_LOCK:
            THREADS.discard(threading.current_thread())


def stop_handler(signum: int, _frame) -> None:
    log(f"stopping signal={signum}")
    STOP.set()
    with STATE_LOCK:
        connections = list(ACTIVE.values())
    for conn in connections:
        _close_connection(conn)


def main() -> int:
    prepare_pi_log()
    signal.signal(signal.SIGTERM, stop_handler)
    signal.signal(signal.SIGINT, stop_handler)
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT))
    server.listen(MAX_CONNECTIONS + 4)
    server.settimeout(1.0)
    actual_host, actual_port = server.getsockname()[:2]
    log(f"listening on {actual_host}:{actual_port}, pi={PI_BIN}, max_connections={MAX_CONNECTIONS}")
    try:
        while not STOP.is_set():
            try:
                conn, addr = server.accept()
            except socket.timeout:
                continue
            except OSError:
                if STOP.is_set():
                    break
                raise
            conn_id = uuid.uuid4().hex[:12]
            if not SLOTS.acquire(blocking=False):
                log(f"busy id={conn_id} from={addr} max_connections={MAX_CONNECTIONS}", error=True)
                send_error(conn, "busy", "pi-bridge 忙，当前活动连接已达上限")
                _close_connection(conn)
                continue
            _mark_active(conn_id, conn)
            thread = threading.Thread(target=connection_wrapper, args=(conn, addr, conn_id), name=f"uu-conn-{conn_id}", daemon=True)
            with STATE_LOCK:
                THREADS.add(thread)
            thread.start()
    finally:
        STOP.set()
        try:
            server.close()
        except OSError:
            pass
        with STATE_LOCK:
            connections = list(ACTIVE.values())
            threads = list(THREADS)
        for conn in connections:
            _close_connection(conn)
        deadline = time.monotonic() + 5
        for thread in threads:
            remaining = max(0.0, deadline - time.monotonic())
            thread.join(timeout=remaining)
        log("stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
