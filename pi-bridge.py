#!/usr/bin/env python3
"""
pi-bridge.py — 远端 pi RPC 的 TCP 桥（UU-bridge 核心）

在远端 Mac 常驻监听一个 TCP 端口。每个新连接：
  1. spawn 一个 `pi --mode rpc --no-session` 子进程
  2. 把 TCP 双向桥接到 pi 的 stdin/stdout（JSONL 协议）
  3. 连接断开时 terminate 子进程

这样主控端通过 UU「端口映射」把本端口映射到本地后，
就能用 nc / curl / 脚本纯 CLI 发 JSONL 任务、读回事件流，
完全不需要 GUI / computer-use。

用法（远端）：
    python3 pi-bridge.py                # 前台跑，默认 127.0.0.1:7007
    PI_BRIDGE_PORT=7007 python3 pi-bridge.py
    # 或由 launchd 常驻（见 com.uu-pi-bridge.plist）

依赖：python3 标准库即可，无第三方包。
"""

import os
import socket
import subprocess
import sys
import threading

HOST = os.environ.get("PI_BRIDGE_HOST", "127.0.0.1")
PORT = int(os.environ.get("PI_BRIDGE_PORT", "7007"))
PI_BIN = os.environ.get("PI_BIN", "/Users/a1/.pi/npm/bin/pi")
# 若远端登录用户不是 a1，用 `which pi` 覆盖 PI_BIN


def bridge_connection(conn: socket.socket, addr):
    """一个 TCP 连接 = 一个 pi RPC 会话。双向转发，直到任一侧关闭。"""
    proc = None
    try:
        proc = subprocess.Popen(
            [PI_BIN, "--mode", "rpc", "--no-session"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )

        stdin_p, stdout_p = proc.stdin, proc.stdout
        assert stdin_p is not None and stdout_p is not None

        def tcp_to_pi():
            # 从 TCP 读一行，写入 pi stdin（JSONL，严格 \n 分隔）
            try:
                f = conn.makefile("r", encoding="utf-8")
                for line in f:
                    stdin_p.write(line)
                    stdin_p.flush()
            except (BrokenPipeError, OSError, ValueError):
                pass
            finally:
                try:
                    stdin_p.close()
                except OSError:
                    pass

        def pi_to_tcp():
            # 从 pi stdout 读一行，写回 TCP
            try:
                for line in stdout_p:
                    conn.sendall(line.encode("utf-8"))
            except (BrokenPipeError, OSError):
                pass

        t_in = threading.Thread(target=tcp_to_pi, daemon=True)
        t_out = threading.Thread(target=pi_to_tcp, daemon=True)
        t_in.start()
        t_out.start()

        # 任一线程结束（连接关闭或 pi 退出）就收尾
        t_in.join()
    finally:
        try:
            conn.close()
        except OSError:
            pass
        if proc is not None:
            try:
                proc.terminate()
            except OSError:
                pass
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()


def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((HOST, PORT))
    srv.listen(8)
    print(f"[pi-bridge] listening on {HOST}:{PORT}, pi={PI_BIN}", flush=True)
    while True:
        conn, addr = srv.accept()
        print(f"[pi-bridge] connection from {addr}", flush=True)
        threading.Thread(target=bridge_connection, args=(conn, addr), daemon=True).start()


if __name__ == "__main__":
    main()
