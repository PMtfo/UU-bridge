#!/usr/bin/env python3
"""uu-pi-remote 的本地协议/生命周期验收，不需要 UU 或真实模型。"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent
BRIDGE = ROOT / "pi-bridge.py"
CLIENT = ROOT / "uu-task.py"
FAKE_PI = ROOT / "fixtures" / "fake-pi-rpc.py"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class BridgeProcess:
    def __init__(self, *, pi_bin: Path = FAKE_PI, max_connections: int = 2):
        self.port = free_port()
        self.tempdir = tempfile.TemporaryDirectory(prefix="uu-bridge-test-")
        self.record = Path(self.tempdir.name) / "requests.log"
        self.stdout_log = Path(self.tempdir.name) / "bridge.stdout.log"
        self.stderr_log = Path(self.tempdir.name) / "bridge.pi.stderr.log"
        env = os.environ.copy()
        env.update({
            "PI_BRIDGE_HOST": "127.0.0.1",
            "PI_BRIDGE_PORT": str(self.port),
            "PI_BIN": str(pi_bin),
            "PI_BRIDGE_CWD": str(ROOT),
            "PI_BRIDGE_MAX_CONNECTIONS": str(max_connections),
            "PI_BRIDGE_EMPTY_TIMEOUT": "0.4",
            "PI_BRIDGE_DRAIN_TIMEOUT": "0.8",
            "PI_BRIDGE_TERMINATE_TIMEOUT": "0.4",
            "PI_BRIDGE_PI_STDERR": str(self.stderr_log),
            "PI_BRIDGE_PI_STDERR_MAX_BYTES": "4096",
            "FAKE_PI_RECORD": str(self.record),
        })
        self.proc = subprocess.Popen(
            [sys.executable, str(BRIDGE)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        deadline = time.monotonic() + 3
        output = ""
        while time.monotonic() < deadline:
            line = self.proc.stdout.readline() if self.proc.stdout else ""
            if line:
                output += line
                if "listening on" in line:
                    return
            elif self.proc.poll() is not None:
                break
        self.stop()
        stderr = self.proc.stderr.read() if self.proc.stderr else ""
        raise AssertionError(f"bridge did not start: stdout={output!r} stderr={stderr!r}")

    def stop(self) -> None:
        if getattr(self, "proc", None) is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=3)
        for stream_name in ("stdin", "stdout", "stderr"):
            stream = getattr(self.proc, stream_name, None) if getattr(self, "proc", None) is not None else None
            if stream is not None:
                stream.close()
        if getattr(self, "tempdir", None) is not None:
            self.tempdir.cleanup()

    def connect(self) -> socket.socket:
        deadline = time.monotonic() + 2
        last_error = None
        while time.monotonic() < deadline:
            try:
                return socket.create_connection(("127.0.0.1", self.port), timeout=1)
            except OSError as exc:
                last_error = exc
                time.sleep(0.01)
        raise AssertionError(f"cannot connect to bridge: {last_error}")


def read_lines(sock: socket.socket, timeout: float = 2) -> list[dict]:
    sock.settimeout(timeout)
    data = bytearray()
    events = []
    while True:
        try:
            chunk = sock.recv(4096)
        except socket.timeout:
            break
        if not chunk:
            break
        data.extend(chunk)
        while b"\n" in data:
            line, _, rest = data.partition(b"\n")
            data = bytearray(rest)
            if line.strip():
                events.append(json.loads(line.decode("utf-8")))
    return events


class UUBridgeTests(unittest.TestCase):
    def setUp(self):
        os.chmod(FAKE_PI, 0o755)
        self.bridge = BridgeProcess()

    def tearDown(self):
        self.bridge.stop()

    def test_same_connection_round_trip_and_half_close(self):
        sock = self.bridge.connect()
        with sock:
            sock.sendall((json.dumps({"id": "r1", "type": "get_state"}) + "\n").encode())
            sock.sendall((json.dumps({"id": "r2", "type": "prompt", "message": "中文"}, ensure_ascii=False) + "\n").encode())
            sock.shutdown(socket.SHUT_WR)
            events = read_lines(sock)
        self.assertTrue(any(e.get("command") == "get_state" and e.get("success") is True for e in events))
        self.assertTrue(any(e.get("type") == "agent_end" for e in events))
        self.assertTrue(any("FAKE_OK_中文" in json.dumps(e, ensure_ascii=False) for e in events))
        self.assertEqual(Path(self.bridge.record).read_text(encoding="utf-8").splitlines(), ["get_state", "prompt"])

    def test_pi_stderr_log_is_created_on_first_run(self):
        self.assertTrue(self.bridge.stderr_log.exists())

    def test_busy_connection_is_explicit(self):
        self.bridge.stop()
        self.bridge = BridgeProcess(max_connections=1)
        first = self.bridge.connect()
        try:
            second = self.bridge.connect()
            with second:
                events = read_lines(second, timeout=1)
            self.assertEqual(events[0].get("code"), "busy")
        finally:
            first.close()

    def test_spawn_failure_is_not_silent(self):
        self.bridge.stop()
        self.bridge = BridgeProcess(pi_bin=Path(self.bridge.tempdir.name) / "does-not-exist")
        sock = self.bridge.connect()
        with sock:
            sock.sendall(b'{"id":"bad","type":"get_state"}\n')
            events = read_lines(sock, timeout=1)
        self.assertEqual(events[0].get("code"), "spawn_failed")

    def test_named_target_uses_target_port_and_reports_route(self):
        with tempfile.TemporaryDirectory(prefix="uu-target-test-") as directory:
            config = Path(directory) / "targets.json"
            config.write_text(json.dumps({
                "version": 1,
                "self": "controller",
                "targets": {
                    "lz-mini": {
                        "device_id": "device-lz",
                        "host": "127.0.0.1",
                        "port": self.bridge.port,
                    }
                },
            }), encoding="utf-8")
            env = os.environ.copy()
            env.update({
                "UU_TARGETS_FILE": str(config),
                "UU_HOST": "127.0.0.1",
                "UU_PORT": str(free_port()),
                "UU_READY_TIMEOUT": "2",
                "UU_CONNECT_TIMEOUT": "1",
            })
            proc = subprocess.run(
                [sys.executable, str(CLIENT), "--target", "lz-mini", "--json", "task"],
                env=env, capture_output=True, text=True, timeout=3,
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report["target"], "lz-mini")
        self.assertEqual(report["target_device_id"], "device-lz")
        self.assertEqual(report["port"], self.bridge.port)
        self.assertEqual(report["result"], "FAKE_OK_中文")

    def test_named_target_rejects_unknown_self_and_invalid_config(self):
        self.bridge.stop()
        cases = [
            (json.dumps({"version": 1, "self": "controller", "targets": {}}), "missing", "target_unknown"),
            (json.dumps({"version": 1, "self": "controller", "targets": {
                "controller": {"device_id": "self", "host": "127.0.0.1", "port": 7007}
            }}), "controller", "target_forbidden"),
            ("{broken", "lz-mini", "target_config"),
        ]
        with tempfile.TemporaryDirectory(prefix="uu-target-errors-") as directory:
            for content, alias, category in cases:
                config = Path(directory) / (alias + ".json")
                config.write_text(content, encoding="utf-8")
                env = os.environ.copy()
                env.update({"UU_TARGETS_FILE": str(config), "UU_PORT": str(free_port())})
                proc = subprocess.run(
                    [sys.executable, str(CLIENT), "--target", alias, "--check", "--json"],
                    env=env, capture_output=True, text=True, timeout=2,
                )
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertEqual(json.loads(proc.stdout)["error"]["category"], category)

    def test_no_prompt_after_client_ready_timeout(self):
        # 真实 uu-task 在 prompt 发出前只允许一次就绪重连；此假服务永远不应看到 prompt。
        self.bridge.stop()
        port = free_port()
        seen = []
        ready = threading.Event()

        def server():
            with socket.socket() as srv:
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                srv.bind(("127.0.0.1", port))
                srv.listen(4)
                ready.set()
                srv.settimeout(2)
                for _ in range(2):
                    try:
                        conn, _ = srv.accept()
                    except socket.timeout:
                        break
                    with conn:
                        conn.settimeout(1)
                        try:
                            conn.recv(4096)
                        except socket.timeout:
                            pass
                        seen.append("get_state_only")

        thread = threading.Thread(target=server, daemon=True)
        thread.start()
        self.assertTrue(ready.wait(1))
        env = os.environ.copy()
        env.update({"UU_HOST": "127.0.0.1", "UU_PORT": str(port), "UU_READY_TIMEOUT": "0.15", "UU_CONNECT_TIMEOUT": "0.5"})
        proc = subprocess.run([sys.executable, str(CLIENT), "task"], env=env, capture_output=True, text=True, timeout=3)
        thread.join(timeout=2)
        self.assertEqual(proc.returncode, 3)
        self.assertEqual(len(seen), 2)
        self.assertNotIn('"type":"prompt"', proc.stdout + proc.stderr)

    def test_client_timeout_after_prompt_is_unknown(self):
        port = free_port()
        prompt_count = []
        ready = threading.Event()

        def server():
            with socket.socket() as srv:
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                srv.bind(("127.0.0.1", port))
                srv.listen(2)
                ready.set()
                conn, _ = srv.accept()
                with conn:
                    stream = conn.makefile("r", encoding="utf-8")
                    first = json.loads(stream.readline())
                    self.assertEqual(first["type"], "get_state")
                    conn.sendall((json.dumps({"id": first["id"], "type": "response", "command": "get_state", "success": True}) + "\n").encode())
                    second = json.loads(stream.readline())
                    if second.get("type") == "prompt":
                        prompt_count.append(1)
                    time.sleep(0.5)

        thread = threading.Thread(target=server, daemon=True)
        thread.start()
        self.assertTrue(ready.wait(1))
        env = os.environ.copy()
        env.update({"UU_HOST": "127.0.0.1", "UU_PORT": str(port), "UU_TIMEOUT": "0.12", "UU_READY_TIMEOUT": "0.5", "UU_CONNECT_TIMEOUT": "0.5"})
        proc = subprocess.run([sys.executable, str(CLIENT), "task"], env=env, capture_output=True, text=True, timeout=3)
        thread.join(timeout=2)
        self.assertEqual(proc.returncode, 5)
        self.assertEqual(prompt_count, [1])
        self.assertIn("执行状态未知", proc.stderr)

    def test_client_returns_on_agent_end_before_server_eof(self):
        port = free_port()
        ready = threading.Event()

        def server():
            with socket.socket() as srv:
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                srv.bind(("127.0.0.1", port))
                srv.listen(2)
                ready.set()
                conn, _ = srv.accept()
                with conn:
                    stream = conn.makefile("r", encoding="utf-8")
                    first = json.loads(stream.readline())
                    conn.sendall((json.dumps({"id": first["id"], "type": "response", "command": "get_state", "success": True}) + "\n").encode())
                    second = json.loads(stream.readline())
                    self.assertEqual(second["type"], "prompt")
                    conn.sendall((json.dumps({"id": second["id"], "type": "response", "command": "prompt", "success": True}) + "\n").encode())
                    conn.sendall((json.dumps({"type": "agent_end", "messages": [{"role": "assistant", "content": [{"type": "text", "text": "EOF_LATER_OK"}]}]}) + "\n").encode())
                    time.sleep(1.5)

        thread = threading.Thread(target=server, daemon=True)
        thread.start()
        self.assertTrue(ready.wait(1))
        env = os.environ.copy()
        env.update({"UU_HOST": "127.0.0.1", "UU_PORT": str(port), "UU_TIMEOUT": "3", "UU_READY_TIMEOUT": "0.5", "UU_CONNECT_TIMEOUT": "0.5"})
        started = time.monotonic()
        proc = subprocess.run([sys.executable, str(CLIENT), "task"], env=env, capture_output=True, text=True, timeout=3)
        elapsed = time.monotonic() - started
        thread.join(timeout=2)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout.strip(), "EOF_LATER_OK")
        self.assertLess(elapsed, 1.0)

    def test_protocol_error_after_prompt_is_explicit(self):
        port = free_port()
        ready = threading.Event()

        def server():
            with socket.socket() as srv:
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                srv.bind(("127.0.0.1", port))
                srv.listen(2)
                ready.set()
                conn, _ = srv.accept()
                with conn:
                    stream = conn.makefile("r", encoding="utf-8")
                    first = json.loads(stream.readline())
                    conn.sendall((json.dumps({"id": first["id"], "type": "response", "command": "get_state", "success": True}) + "\n").encode())
                    second = json.loads(stream.readline())
                    self.assertEqual(second["type"], "prompt")
                    conn.sendall(b"{not-json}\n")
                    time.sleep(0.2)

        thread = threading.Thread(target=server, daemon=True)
        thread.start()
        self.assertTrue(ready.wait(1))
        env = os.environ.copy()
        env.update({"UU_HOST": "127.0.0.1", "UU_PORT": str(port), "UU_TIMEOUT": "2", "UU_READY_TIMEOUT": "0.5", "UU_CONNECT_TIMEOUT": "0.5"})
        proc = subprocess.run([sys.executable, str(CLIENT), "--json", "task"], env=env, capture_output=True, text=True, timeout=3)
        thread.join(timeout=2)
        self.assertEqual(proc.returncode, 4)
        self.assertEqual(json.loads(proc.stdout)["error"]["category"], "protocol")

    def test_interaction_request_is_not_waited_forever(self):
        port = free_port()
        ready = threading.Event()

        def server():
            with socket.socket() as srv:
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                srv.bind(("127.0.0.1", port))
                srv.listen(2)
                ready.set()
                conn, _ = srv.accept()
                with conn:
                    stream = conn.makefile("r", encoding="utf-8")
                    first = json.loads(stream.readline())
                    conn.sendall((json.dumps({"id": first["id"], "type": "response", "command": "get_state", "success": True}) + "\n").encode())
                    second = json.loads(stream.readline())
                    self.assertEqual(second["type"], "prompt")
                    conn.sendall(b'{"type":"user_input_request","requestId":"interaction-1"}\n')
                    time.sleep(0.2)

        thread = threading.Thread(target=server, daemon=True)
        thread.start()
        self.assertTrue(ready.wait(1))
        env = os.environ.copy()
        env.update({"UU_HOST": "127.0.0.1", "UU_PORT": str(port), "UU_TIMEOUT": "2", "UU_READY_TIMEOUT": "0.5", "UU_CONNECT_TIMEOUT": "0.5"})
        proc = subprocess.run([sys.executable, str(CLIENT), "--json", "task"], env=env, capture_output=True, text=True, timeout=3)
        thread.join(timeout=2)
        self.assertEqual(proc.returncode, 4)
        self.assertEqual(json.loads(proc.stdout)["error"]["category"], "interaction_required")


if __name__ == "__main__":
    unittest.main(verbosity=2)
