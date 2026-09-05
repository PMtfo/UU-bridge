#!/usr/bin/env bash
# rpc-send.sh — 向对端 tmux pi-rpc 发送一条 NDJSON 命令，按 request id 匹配响应
#
# 这是京君侧的"RPC 客户端"。
# 通道：本机 zsh → uuyc-cli term → 对端 a1 的 zsh → tmux send-keys
#       → pi --mode rpc stdin → pi stdout → tmux pane → capture-pane
# 不开任何对外 socket；通道路径明确可审计。
#
# 用法：
#   ./rpc-send.sh '<NDJSON 单行>'
#   echo '{"id":"cp62-1","type":"get_state"}' | ./rpc-send.sh
#
# 环境变量：
#   PI_TMUX_TARGET  tmux 的 session 名称（默认 pi-rpc）
#   RPC_TIMEOUT     等待响应的最长秒数（默认 30）
#   RPC_LOOKBACK    capture-pane 回看行数（默认 400）
#
# 退出码：
#   0  找到匹配的响应且 success=true
#   1  找到响应但 success=false（输出响应）
#   2  超时未找到匹配响应
#   3  参数错误

set -euo pipefail

INPUT="${1:-$(cat)}"

if [[ -z "$INPUT" ]]; then
  echo "[rpc-send] 用法: $0 '<NDJSON 单行>'" >&2
  exit 3
fi

# 提取 id（用 jq 必须安装）
if ! command -v jq >/dev/null 2>&1; then
  echo "[rpc-send] 缺少 jq，请先 brew install jq" >&2
  exit 3
fi

ID="$(printf '%s' "$INPUT" | jq -r '.id // empty')"
if [[ -z "$ID" ]]; then
  echo "[rpc-send] NDJSON 必须有 .id 字段: $INPUT" >&2
  exit 3
fi

TMUX_TARGET="${PI_TMUX_TARGET:-pi-rpc}"
TIMEOUT="${RPC_TIMEOUT:-30}"
LOOKBACK="${RPC_LOOKBACK:-400}"

# 简单幂等校验：tmux session 必须存在
if ! tmux has-session -t "$TMUX_TARGET" 2>/dev/null; then
  echo "[rpc-send] tmux session '$TMUX_TARGET' 不存在" >&2
  exit 2
fi

# 发送命令到 pane 的 stdin
# 用 -l 防止特殊字符被解释
tmux send-keys -t "$TMUX_TARGET" -l "$INPUT"
tmux send-keys -t "$TMUX_TARGET" Enter

deadline=$(( $(date +%s) + TIMEOUT ))
matched=""

while (( $(date +%s) < deadline )); do
  buf="$(tmux capture-pane -t "$TMUX_TARGET" -p -S "-${LOOKBACK}" || true)"

  # 在回看 buffer 里找匹配 id 的 response 帧
  # pi 的 NDJSON 一行一帧；用 jq 逐行 parse
  matched="$(printf '%s\n' "$buf" | jq -c --arg id "$ID" 'select(.id == $id and .type == "response")' 2>/dev/null | tail -n1 || true)"

  if [[ -n "$matched" ]]; then
    # 检查 success
    success="$(printf '%s' "$matched" | jq -r '.success // false')"
    if [[ "$success" == "true" ]]; then
      printf '%s\n' "$matched"
      exit 0
    else
      printf '%s\n' "$matched" >&2
      exit 1
    fi
  fi

  sleep 0.2
done

echo "[rpc-send] TIMEOUT after ${TIMEOUT}s waiting for id=$ID" >&2
echo "[rpc-send] 最近 pane 输出（最后 30 行）：" >&2
tmux capture-pane -t "$TMUX_TARGET" -p -S -30 >&2 || true
exit 2
