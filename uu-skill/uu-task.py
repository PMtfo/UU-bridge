#!/usr/bin/env python3
"""同步调用 UU 端口映射后的 pi RPC bridge。

日常入口只有这一份客户端：

    python3 uu-task.py "任务"
    python3 uu-task.py --check
    python3 uu-task.py --json "任务"

协议是 JSONL over TCP。一次普通任务使用同一条 TCP 连接、同一个 pi 会话，
先做无副作用的 ``get_state`` 就绪检查，再发送一次 ``prompt``。prompt 发出
以后不自动重试：连接断开或超时只能报告“执行状态未知”，避免重复执行有副作用
的命令。
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import sys
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Optional


EXIT_OK = 0
EXIT_ARGS = 2
EXIT_READY = 3
EXIT_REMOTE = 4
EXIT_UNKNOWN = 5

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 7007
DEFAULT_TASK_TIMEOUT = 180.0
DEFAULT_CONNECT_TIMEOUT = 10.0
DEFAULT_READY_TIMEOUT = 15.0
MAX_FRAME_BYTES = 8 * 1024 * 1024
DEFAULT_TARGETS_FILE = Path.home() / ".config" / "uu-bridge" / "targets.json"


class ClientError(Exception):
    """带有稳定退出码和机器可读类别的客户端错误。"""

    def __init__(self, category: str, message: str, exit_code: int):
        super().__init__(message)
        self.category = category
        self.message = message
        self.exit_code = exit_code


class ReadTimeout(Exception):
    pass


class ConnectionEnded(Exception):
    pass


class ProtocolError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    host: str
    port: int
    task_timeout: float
    connect_timeout: float
    ready_timeout: float
    target: Optional[str] = None
    target_device_id: Optional[str] = None


@dataclass
class RunResult:
    request_id: str
    mode: str
    status: str
    phase: str
    elapsed_s: float
    result: Optional[str] = None
    error: Optional[dict[str, str]] = None
    terminal_event: Optional[str] = None
    target: Optional[str] = None
    target_device_id: Optional[str] = None
    host: Optional[str] = None
    port: Optional[int] = None


def _env_text(name: str, default: str) -> str:
    value = os.environ.get(name, default).strip()
    if not value:
        raise ClientError("config", f"环境变量 {name} 不能为空", EXIT_ARGS)
    return value


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.environ.get(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise ClientError("config", f"{name} 必须是整数", EXIT_ARGS) from exc
    if not minimum <= value <= maximum:
        raise ClientError("config", f"{name} 必须在 {minimum} 到 {maximum} 之间", EXIT_ARGS)
    return value


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, str(default)).strip()
    try:
        value = float(raw)
    except ValueError as exc:
        raise ClientError("config", f"{name} 必须是数字", EXIT_ARGS) from exc
    if value <= 0:
        raise ClientError("config", f"{name} 必须大于 0", EXIT_ARGS)
    return value


def _targets_path() -> Path:
    raw = os.environ.get("UU_TARGETS_FILE", "").strip()
    return Path(raw).expanduser() if raw else DEFAULT_TARGETS_FILE


def _load_target(alias: str) -> tuple[str, int, str]:
    path = _targets_path()
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ClientError("target_config", f"目标配置不存在: {path}", EXIT_ARGS) from exc
    except OSError as exc:
        raise ClientError("target_config", f"无法读取目标配置 {path}: {exc}", EXIT_ARGS) from exc
    except json.JSONDecodeError as exc:
        raise ClientError("target_config", f"目标配置 JSON 无效 {path}: {exc.msg}", EXIT_ARGS) from exc

    if not isinstance(document, dict) or document.get("version") != 1:
        raise ClientError("target_config", "目标配置必须是 version=1 的 JSON 对象", EXIT_ARGS)
    self_alias = document.get("self")
    if not isinstance(self_alias, str) or not self_alias.strip():
        raise ClientError("target_config", "目标配置缺少非空 self", EXIT_ARGS)
    if alias == self_alias:
        raise ClientError("target_forbidden", f"目标 {alias} 是本机角色，不允许调用", EXIT_ARGS)

    targets = document.get("targets")
    if not isinstance(targets, dict):
        raise ClientError("target_config", "目标配置缺少 targets 对象", EXIT_ARGS)
    entry = targets.get(alias)
    if entry is None:
        raise ClientError("target_unknown", f"未配置目标 {alias}；不会回退到默认端口", EXIT_ARGS)
    if not isinstance(entry, dict):
        raise ClientError("target_config", f"目标 {alias} 的配置必须是对象", EXIT_ARGS)

    host = entry.get("host")
    device_id = entry.get("device_id")
    port = entry.get("port")
    if not isinstance(host, str) or not host.strip():
        raise ClientError("target_config", f"目标 {alias} 缺少有效 host", EXIT_ARGS)
    if not isinstance(device_id, str) or not device_id.strip():
        raise ClientError("target_config", f"目标 {alias} 缺少有效 device_id", EXIT_ARGS)
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ClientError("target_config", f"目标 {alias} 的 port 必须是 1-65535 整数", EXIT_ARGS)
    return host.strip(), port, device_id.strip()


def load_config(args: argparse.Namespace) -> Config:
    target = (getattr(args, "target", None) or "").strip() or None
    target_device_id = None
    if target is None:
        host = _env_text("UU_HOST", DEFAULT_HOST)
        port = _env_int("UU_PORT", DEFAULT_PORT, 1, 65535)
    else:
        host, port, target_device_id = _load_target(target)

    def override(env_name: str, cli_value: Optional[float], default: float) -> float:
        if cli_value is not None:
            if cli_value <= 0:
                raise ClientError("config", f"{env_name} 必须大于 0", EXIT_ARGS)
            return cli_value
        return _env_float(env_name, default)

    return Config(
        host=host,
        port=port,
        task_timeout=override("UU_TIMEOUT", args.timeout, DEFAULT_TASK_TIMEOUT),
        connect_timeout=override("UU_CONNECT_TIMEOUT", args.connect_timeout, DEFAULT_CONNECT_TIMEOUT),
        ready_timeout=override("UU_READY_TIMEOUT", args.ready_timeout, DEFAULT_READY_TIMEOUT),
        target=target,
        target_device_id=target_device_id,
    )


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ReadTimeout
    return remaining


def _send_json(sock: socket.socket, payload: dict[str, Any], deadline: float) -> None:
    data = (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    try:
        sock.settimeout(_remaining(deadline))
        sock.sendall(data)
    except socket.timeout as exc:
        raise ReadTimeout from exc
    except OSError as exc:
        raise ConnectionError(str(exc)) from exc


class JsonlReader:
    """处理 TCP 分包、粘包和 UTF-8 跨包。"""

    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.buffer = bytearray()

    def next_event(self, deadline: float) -> dict[str, Any]:
        while True:
            newline = self.buffer.find(b"\n")
            if newline >= 0:
                raw = bytes(self.buffer[:newline])
                del self.buffer[: newline + 1]
                raw = raw.rstrip(b"\r")
                if not raw.strip():
                    continue
                try:
                    text = raw.decode("utf-8", errors="strict")
                except UnicodeDecodeError as exc:
                    raise ProtocolError(f"JSONL 行不是合法 UTF-8: {exc}") from exc
                try:
                    event = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise ProtocolError(f"损坏的 JSONL: {exc.msg}") from exc
                if not isinstance(event, dict):
                    raise ProtocolError("JSONL 顶层必须是对象")
                return event

            if len(self.buffer) > MAX_FRAME_BYTES:
                raise ProtocolError(f"JSONL 帧超过 {MAX_FRAME_BYTES} 字节限制")
            try:
                self.sock.settimeout(_remaining(deadline))
                chunk = self.sock.recv(4096)
            except socket.timeout as exc:
                raise ReadTimeout from exc
            except OSError as exc:
                raise ConnectionError(str(exc)) from exc
            if not chunk:
                if self.buffer.strip():
                    raise ProtocolError("连接在 JSONL 行结束前关闭")
                raise ConnectionEnded
            self.buffer.extend(chunk)


def _error_value(event: dict[str, Any]) -> Optional[str]:
    for key in ("error", "errorMessage", "message"):
        value = event.get(key)
        if value not in (None, "", False):
            if isinstance(value, dict):
                value = value.get("message") or value.get("code") or repr(value)
            return str(value)
    return None


def _event_is_error(event: dict[str, Any]) -> bool:
    if event.get("isError") is True or event.get("success") is False:
        return True
    candidates: list[Any] = [event.get("message")]
    messages = event.get("messages")
    if isinstance(messages, list):
        candidates.extend(messages)
    for message in candidates:
        if isinstance(message, dict) and message.get("stopReason") in {"error", "aborted"}:
            return True
    return False


def _text_from_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        if content.get("type") in (None, "text", "output_text"):
            return str(content.get("text", ""))
        return ""
    if isinstance(content, list):
        return "".join(_text_from_content(item) for item in content)
    return ""


def _assistant_texts(event: dict[str, Any]) -> list[str]:
    candidates: list[Any] = []
    messages = event.get("messages")
    if isinstance(messages, list):
        candidates.extend(messages)
    message = event.get("message")
    if isinstance(message, dict):
        candidates.append(message)
    if event.get("role") == "assistant":
        candidates.append(event)

    texts: list[str] = []
    for item in candidates:
        if not isinstance(item, dict) or item.get("role") != "assistant":
            continue
        text = _text_from_content(item.get("content", item.get("text", ""))).strip()
        if text:
            texts.append(text)
    return texts


def _is_interaction_request(event: dict[str, Any]) -> bool:
    event_type = event.get("type")
    if event_type in {"user_input_request", "input_request", "approval_request", "interaction_request"}:
        return True
    if event_type != "extension_ui_request":
        return False
    # 当前远端 pi 的 get_state 会发被动的 extension_ui_request；只有事件明确
    # 声明需要用户输入/批准时才把它视为交互，避免健康检查被误判。
    return bool(
        event.get("requiresInteraction")
        or event.get("requires_interaction")
        or event.get("needsInput")
        or event.get("needs_input")
        or event.get("inputSchema")
        or event.get("approval")
    )


def _belongs_to(event: dict[str, Any], request_id: str) -> bool:
    for key in ("id", "promptId", "prompt_id", "requestId", "request_id"):
        if key in event and event[key] not in (None, ""):
            return event[key] == request_id
    return True


def _ready_response(event: dict[str, Any], request_id: str) -> Optional[bool]:
    """返回 True=成功，None=继续等待。"""
    if event.get("type") == "error":
        code = str(event.get("code") or "bridge_error")
        message = str(event.get("message") or code)
        raise ClientError(code, message, EXIT_READY)
    if event.get("type") != "response" or event.get("id") != request_id:
        return None
    if event.get("command") != "get_state":
        raise ProtocolError("get_state 响应缺少匹配的 command=get_state")
    if event.get("success") is not True:
        raise ClientError("remote_get_state", _error_value(event) or "远端 get_state 失败", EXIT_READY)
    return True


def _prompt_ack(event: dict[str, Any], request_id: str) -> Optional[bool]:
    if event.get("type") == "error":
        raise ClientError(str(event.get("code") or "bridge_error"), str(event.get("message") or "远端 bridge 错误"), EXIT_REMOTE)
    if event.get("type") != "response" or event.get("id") != request_id:
        return None
    if _event_is_error(event):
        raise ClientError("remote_prompt", _error_value(event) or "远端拒绝 prompt", EXIT_REMOTE)
    return True


def _connect_and_ready(config: Config, request_id: str, overall_deadline: float, log: Callable[[str], None]) -> tuple[socket.socket, JsonlReader]:
    last_error: Optional[str] = None
    last_category = "rpc_ready"
    for attempt in range(1, 3):
        sock: Optional[socket.socket] = None
        ready_id = f"{request_id}-ready-{attempt}"
        try:
            log(f"connecting {config.host}:{config.port} (attempt {attempt}/2)")
            connect_deadline = min(time.monotonic() + config.connect_timeout, overall_deadline)
            sock = socket.create_connection((config.host, config.port), timeout=_remaining(connect_deadline))
            log("connected")
            reader = JsonlReader(sock)
            ready_deadline = min(time.monotonic() + config.ready_timeout, overall_deadline)
            _send_json(sock, {"id": ready_id, "type": "get_state"}, ready_deadline)
            while True:
                event = reader.next_event(ready_deadline)
                if _is_interaction_request(event):
                    raise ClientError("interaction_required", "RPC 就绪阶段需要用户交互", EXIT_READY)
                outcome = _ready_response(event, ready_id)
                if outcome is True:
                    log("rpc_ready")
                    return sock, reader
        except (OSError, ConnectionError, ConnectionEnded, ReadTimeout, ProtocolError, ClientError) as exc:
            last_error = str(exc)
            if isinstance(exc, ClientError):
                last_category = exc.category
            elif isinstance(exc, ReadTimeout):
                last_category = "rpc_ready_timeout"
            elif isinstance(exc, ConnectionEnded):
                last_category = "rpc_ready_eof"
            elif isinstance(exc, ProtocolError):
                last_category = "protocol"
            else:
                last_category = "connect"
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
            if attempt < 2:
                log(f"rpc_ready failed; reconnect once: {last_error}")
                continue
    raise ClientError(last_category, last_error or "RPC 就绪失败", EXIT_READY)


def _run_prompt(sock: socket.socket, reader: JsonlReader, request_id: str, message: str, deadline: float, log: Callable[[str], None]) -> tuple[str, str]:
    prompt_id = f"{request_id}-prompt"
    _send_json(sock, {"id": prompt_id, "type": "prompt", "message": message}, deadline)
    log("prompt_sent")
    log("executing")
    last_assistant_text = ""
    prompt_ack = False
    while True:
        event = reader.next_event(deadline)
        if _is_interaction_request(event):
            raise ClientError("interaction_required", "远端任务需要用户交互", EXIT_REMOTE)
        for text in _assistant_texts(event):
            last_assistant_text = text

        if event.get("type") == "agent_end" and _belongs_to(event, prompt_id):
            if _event_is_error(event):
                raise ClientError("model_error", _error_value(event) or "agent_end 报告错误", EXIT_REMOTE)
            final_texts = _assistant_texts(event)
            final_text = (final_texts[-1] if final_texts else last_assistant_text).strip()
            if not final_text:
                raise ClientError("empty_result", "agent_end 没有 assistant 文本", EXIT_REMOTE)
            return final_text, "agent_end"

        # 远端当前版本同时会发 agent_settled。它不是 prompt ACK；仅在没有
        # 明确错误且已经捕获 assistant 文本时作为兼容终止事件，避免对未知的
        # settled 语义盲信，也避免旧协议永远等到总超时。
        if event.get("type") == "agent_settled" and _belongs_to(event, prompt_id):
            if _event_is_error(event):
                raise ClientError("model_error", _error_value(event) or "agent_settled 报告错误", EXIT_REMOTE)
            final_texts = _assistant_texts(event)
            final_text = (final_texts[-1] if final_texts else last_assistant_text).strip()
            if final_text:
                return final_text, "agent_settled"
            raise ClientError("empty_result", "agent_settled 没有 assistant 文本", EXIT_REMOTE)

        ack = _prompt_ack(event, prompt_id)
        if ack is True:
            prompt_ack = True
        # prompt_ack 只表示已接收；不能作为任务完成依据。
        _ = prompt_ack


def run(args: argparse.Namespace, log: Callable[[str], None]) -> tuple[RunResult, int]:
    config = load_config(args)
    request_id = f"uu-{uuid.uuid4().hex}"
    started = time.monotonic()
    mode = "check" if args.check else "task"
    deadline = started + config.task_timeout
    sock: Optional[socket.socket] = None
    try:
        sock, reader = _connect_and_ready(config, request_id, deadline, log)
        if args.check:
            elapsed = time.monotonic() - started
            return RunResult(request_id, mode, "success", "rpc_ready", elapsed, result="ok",
                             target=config.target, target_device_id=config.target_device_id,
                             host=config.host, port=config.port), EXIT_OK
        try:
            result, terminal_event = _run_prompt(sock, reader, request_id, args.message, deadline, log)
        except ReadTimeout as exc:
            raise ClientError("task_timeout", f"任务总时限 {config.task_timeout:g}s 已到，执行状态未知", EXIT_UNKNOWN) from exc
        except ConnectionEnded as exc:
            raise ClientError("eof", "任务发送后远端连接 EOF，执行状态未知", EXIT_UNKNOWN) from exc
        except (OSError, ConnectionError) as exc:
            raise ClientError("disconnected", f"任务发送后连接断开，执行状态未知: {exc}", EXIT_UNKNOWN) from exc
        except ProtocolError as exc:
            raise ClientError("protocol", str(exc), EXIT_REMOTE) from exc
        elapsed = time.monotonic() - started
        log(f"completed terminal={terminal_event} elapsed={elapsed:.3f}s")
        return RunResult(request_id, mode, "success", "completed", elapsed, result=result,
                         terminal_event=terminal_event, target=config.target,
                         target_device_id=config.target_device_id, host=config.host,
                         port=config.port), EXIT_OK
    except ClientError as exc:
        elapsed = time.monotonic() - started
        status = "unknown" if exc.exit_code == EXIT_UNKNOWN else "failed"
        if exc.exit_code == EXIT_UNKNOWN:
            phase = "unknown"
        elif exc.exit_code == EXIT_READY:
            phase = "rpc_ready"
        elif exc.exit_code == EXIT_REMOTE:
            phase = "executing"
        else:
            phase = "failed"
        return RunResult(request_id, mode, status, phase, elapsed,
                         error={"category": exc.category, "message": exc.message},
                         target=config.target, target_device_id=config.target_device_id,
                         host=config.host, port=config.port), exc.exit_code
    except ReadTimeout:
        elapsed = time.monotonic() - started
        return RunResult(request_id, mode, "failed", "rpc_ready", elapsed,
                         error={"category": "rpc_ready_timeout", "message": "RPC 就绪超时"},
                         target=config.target, target_device_id=config.target_device_id,
                         host=config.host, port=config.port), EXIT_READY
    except ConnectionEnded:
        elapsed = time.monotonic() - started
        return RunResult(request_id, mode, "failed", "rpc_ready", elapsed,
                         error={"category": "rpc_ready_eof", "message": "RPC 就绪阶段远端 EOF"},
                         target=config.target, target_device_id=config.target_device_id,
                         host=config.host, port=config.port), EXIT_READY
    except (OSError, ConnectionError, ProtocolError) as exc:
        elapsed = time.monotonic() - started
        category = "protocol" if isinstance(exc, ProtocolError) else "connect"
        return RunResult(request_id, mode, "failed", "rpc_ready", elapsed,
                         error={"category": category, "message": str(exc)},
                         target=config.target, target_device_id=config.target_device_id,
                         host=config.host, port=config.port), EXIT_READY
    finally:
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="通过 UU TCP 端口映射同步调用远端 pi")
    parser.add_argument("message", nargs="?", help="要交给远端 pi 的任务")
    parser.add_argument("--target", help="按 targets.json 中的别名选择目标")
    parser.add_argument("--check", action="store_true", help="只做带 UUID 的 get_state 健康检查")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出结果和错误")
    parser.add_argument("--timeout", type=float, default=None, help="任务总时限，默认 UU_TIMEOUT 或 180 秒")
    parser.add_argument("--connect-timeout", type=float, default=None, help="单次连接时限，默认 UU_CONNECT_TIMEOUT 或 10 秒")
    parser.add_argument("--ready-timeout", type=float, default=None, help="RPC 就绪时限，默认 UU_READY_TIMEOUT 或 15 秒")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        if args.check and args.message is not None:
            parser.error("--check 不能和任务文本同时使用")
        if not args.check and args.message is None:
            parser.error("需要任务文本，或使用 --check")

        def log(message: str) -> None:
            print(f"[uu-task] {message}", file=sys.stderr, flush=True)

        result, exit_code = run(args, log)
    except ClientError as exc:
        result = RunResult("", "check" if "args" in locals() and getattr(args, "check", False) else "task", "failed", "failed", 0.0, error={"category": exc.category, "message": exc.message})
        exit_code = exc.exit_code
    except SystemExit:
        raise

    if args.json:
        print(json.dumps(result.__dict__, ensure_ascii=False, separators=(",", ":")))
    elif exit_code == EXIT_OK:
        print(result.result or "")
    else:
        error = result.error or {"category": "unknown", "message": "未知错误"}
        print(f"[uu-task] {error['category']}: {error['message']}", file=sys.stderr, flush=True)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
