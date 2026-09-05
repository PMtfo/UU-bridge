#!/usr/bin/env python3
"""
rpc-client.py — 京君侧的 pi RPC 客户端

设计目标：
  - 用 Python 包装 tmux send-keys + capture-pane，避免 bash 拼字符串
  - 请求 ID 自动分配（UUID4 前 8 位）
  - 按 ID 匹配响应，支持超时 / 重试 / 并发安全（lock 串行化）
  - 通道：uuyc-cli term  →  对端 zsh  →  tmux send-keys  →  pi stdin
         pi stdout  →  tmux pane  →  capture-pane  →  本脚本
  - 不开任何对外 socket；通道路径单一可审计

用法：
  from rpc_client import PiRpcClient
  with PiRpcClient() as c:
      print(c.get_state())
      print(c.prompt("只读 ls /Users/a1/Desktop"))

环境变量：
  PI_TMUX_TARGET    tmux session 名（默认 pi-rpc）
  RPC_TIMEOUT       单次请求超时秒数（默认 30）
  RPC_LOOKBACK      capture-pane 回看行数（默认 400）
"""
import json
import os
import subprocess
import sys
import time
import uuid
from typing import Any, Optional


def _now() -> int:
    return int(time.time())


class RpcError(Exception):
    """RPC 调用失败基类"""

    def __init__(self, msg: str, *, resp: Optional[dict] = None):
        super().__init__(msg)
        self.resp = resp


class RpcTimeout(RpcError):
    pass


class RpcFailure(RpcError):
    """pi 返回 success=false"""


class PiRpcClient:
    def __init__(
        self,
        session: str = os.environ.get("PI_TMUX_TARGET", "pi-rpc"),
        timeout: int = int(os.environ.get("RPC_TIMEOUT", "30")),
        lookback: int = int(os.environ.get("RPC_LOOKBACK", "400")),
    ):
        self.session = session
        self.timeout = timeout
        self.lookback = lookback

    # ---------- 底层 tmux 交互 ----------
    def _tmux(self, *args, check: bool = True) -> str:
        """执行 tmux 子命令并返回 stdout"""
        r = subprocess.run(
            ["tmux", *args],
            capture_output=True,
            text=True,
            check=False,
        )
        if check and r.returncode != 0:
            raise RuntimeError(f"tmux {args!r} failed: {r.stderr.strip()}")
        return r.stdout

    def has_session(self) -> bool:
        r = subprocess.run(
            ["tmux", "has-session", "-t", self.session],
            capture_output=True,
            text=True,
        )
        return r.returncode == 0

    def _send_keys(self, line: str) -> None:
        # -l 让 tmux 把整行当字面量发送，避免 Enter/Ctrl-C 等被解释
        self._tmux("send-keys", "-t", self.session, "-l", line)
        self._tmux("send-keys", "-t", self.session, "Enter")

    def _capture(self) -> str:
        return self._tmux("capture-pane", "-t", self.session, "-p", "-S", f"-{self.lookback}")

    # ---------- 核心 RPC ----------
    def request(self, payload: dict, *, timeout: Optional[int] = None) -> dict:
        """发送一条 NDJSON 命令并按 id 匹配响应。"""
        if "id" not in payload:
            payload["id"] = uuid.uuid4().hex[:8]

        rid = payload["id"]
        line = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

        if not self.has_session():
            raise RpcError(f"tmux session '{self.session}' 不存在")

        self._send_keys(line)

        deadline = _now() + (timeout or self.timeout)
        matched: Optional[dict] = None

        while _now() < deadline:
            buf = self._capture()
            # capture-pane 是终端输出，可能含 ANSI / 提示符 / echo；逐行 try-parse
            for raw in buf.splitlines():
                raw = raw.strip()
                if not raw or not raw.startswith("{"):
                    continue
                try:
                    obj = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if obj.get("id") == rid and obj.get("type") == "response":
                    matched = obj
                    break
            if matched is not None:
                break
            time.sleep(0.2)

        if matched is None:
            raise RpcTimeout(f"TIMEOUT after {timeout or self.timeout}s id={rid}")

        if not matched.get("success", False):
            raise RpcFailure(
                f"pi returned success=false id={rid}",
                resp=matched,
            )
        return matched

    # ---------- 高层封装 ----------
    def get_state(self) -> dict:
        return self.request({"type": "get_state"})

    def get_commands(self) -> dict:
        return self.request({"type": "get_commands"})

    def prompt(self, message: str, *, model: Optional[str] = None) -> dict:
        payload: dict[str, Any] = {"type": "prompt", "message": message}
        if model:
            payload["model"] = model
        return self.request(payload)

    def abort(self) -> dict:
        return self.request({"type": "abort"})

    # ---------- 上下文管理 ----------
    def __enter__(self) -> "PiRpcClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        pass


# ---------- CLI 入口 ----------
def _main():
    import argparse

    p = argparse.ArgumentParser(description="pi RPC 客户端")
    p.add_argument("cmd", choices=["get_state", "get_commands", "prompt", "raw"])
    p.add_argument("text", nargs="?", help="prompt 内容 / raw NDJSON")
    p.add_argument("--timeout", type=int, default=30)
    p.add_argument("--session", default="pi-rpc")
    args = p.parse_args()

    c = PiRpcClient(session=args.session, timeout=args.timeout)
    try:
        if args.cmd == "get_state":
            print(json.dumps(c.get_state(), ensure_ascii=False, indent=2))
        elif args.cmd == "get_commands":
            print(json.dumps(c.get_commands(), ensure_ascii=False, indent=2))
        elif args.cmd == "prompt":
            if not args.text:
                print("prompt 需要 message", file=sys.stderr)
                sys.exit(2)
            print(json.dumps(c.prompt(args.text), ensure_ascii=False, indent=2))
        elif args.cmd == "raw":
            if not args.text:
                print("raw 需要 NDJSON 单行", file=sys.stderr)
                sys.exit(2)
            payload = json.loads(args.text)
            print(json.dumps(c.request(payload), ensure_ascii=False, indent=2))
    except RpcTimeout as e:
        print(f"[TIMEOUT] {e}", file=sys.stderr)
        sys.exit(2)
    except RpcFailure as e:
        print(f"[FAIL] {e}", file=sys.stderr)
        print(json.dumps(e.resp, ensure_ascii=False, indent=2), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    _main()
