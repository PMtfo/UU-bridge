#!/usr/bin/env python3
"""
uu-task.py — 主控端 CLI：通过 UU 端口映射发任务给远端 pi，读回结果

前置（一次性）：
  1. 远端 Mac 已跑 pi-bridge.py（launchd 常驻，监听 127.0.0.1:7007）
  2. UU 端口映射已把「远端 127.0.0.1:7007」映射到「本地 127.0.0.1:7007」

用法：
    # 查天气
    python3 uu-task.py "查一下今天北京天气，用中文回答"
    # 指定本地端口 / 超时
    UU_PORT=17007 UU_TIMEOUT=120 python3 uu-task.py "任务内容"

协议：纯 JSONL over TCP。发一行 {"id","type":"prompt","message"}，
读回事件流，直到 agent_end（携带最终回复）或 agent_settled。
"""

import json
import os
import socket
import sys
import time

HOST = os.environ.get("UU_HOST", "127.0.0.1")
PORT = int(os.environ.get("UU_PORT", "7007"))
TIMEOUT = int(os.environ.get("UU_TIMEOUT", "180"))


def send_task(message: str) -> str:
    task_id = f"uu-{int(time.time() * 1000)}"
    req = json.dumps({"id": task_id, "type": "prompt", "message": message}, ensure_ascii=False) + "\n"

    s = socket.create_connection((HOST, PORT), timeout=10)
    s.settimeout(TIMEOUT)
    s.sendall(req.encode("utf-8"))

    final_text = []
    buf = b""
    # 读取 JSONL 事件流
    while True:
        try:
            chunk = s.recv(4096)
        except socket.timeout:
            print(f"[uu-task] timeout after {TIMEOUT}s", file=sys.stderr)
            break
        if not chunk:
            break
        buf += chunk
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line.decode("utf-8"))
            except json.JSONDecodeError:
                continue
            t = ev.get("type")
            if t == "agent_end":
                # 最终回复在 messages 里，取最后一条 assistant 文本
                for m in ev.get("messages", []):
                    if m.get("role") == "assistant":
                        for c in m.get("content", []):
                            if c.get("type") == "text":
                                final_text.append(c["text"])
                break
            elif t == "agent_settled":
                break
    s.close()
    return "\n".join(final_text).strip() or "(no assistant text captured)"


def main():
    if len(sys.argv) < 2:
        print("用法: uu-task.py <任务内容>", file=sys.stderr)
        sys.exit(2)
    message = sys.argv[1]
    print(f"[uu-task] -> {HOST}:{PORT} 任务: {message[:60]}...", file=sys.stderr)
    result = send_task(message)
    print(result)


if __name__ == "__main__":
    main()
