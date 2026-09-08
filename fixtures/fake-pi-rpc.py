#!/usr/bin/env python3
"""只用于 uu-pi-remote 本地测试的最小 pi RPC 替身。"""

from __future__ import annotations

import json
import os
import sys
import time


def emit(event: dict, split: bool = False) -> None:
    data = (json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    if split and len(data) > 3:
        midpoint = len(data) // 2
        sys.stdout.buffer.write(data[:midpoint])
        sys.stdout.buffer.flush()
        time.sleep(0.01)
        sys.stdout.buffer.write(data[midpoint:])
    else:
        sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def record(kind: str) -> None:
    path = os.environ.get("FAKE_PI_RECORD")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(kind + "\n")


for raw in sys.stdin.buffer:
    if not raw.strip():
        continue
    try:
        request = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        emit({"type": "response", "success": False, "error": str(exc)})
        continue
    request_type = request.get("type")
    record(request_type or "unknown")
    if request_type == "get_state":
        emit({"type": "extension_ui_request", "method": "passive_status"}, split=True)
        emit({"id": request.get("id"), "type": "response", "command": "get_state", "success": True, "data": {"fake": True}}, split=True)
    elif request_type == "prompt":
        emit({"id": request.get("id"), "type": "response", "command": "prompt", "success": True})
        emit({"type": "agent_start", "id": request.get("id")})
        emit({
            "type": "agent_end",
            "id": request.get("id"),
            "messages": [{"role": "assistant", "content": [{"type": "text", "text": "FAKE_OK_中文"}]}],
        }, split=True)
