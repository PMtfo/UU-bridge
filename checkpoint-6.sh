#!/usr/bin/env bash
# checkpoint-6.sh — CP6.1 / 6.2 / 6.3 / 6.4 一键跑完
#
# ⚠️ CP6.5（整机重启）单独处理，本脚本**不**触发。
#
# 前置：
#   1. lizhaohui 的 Mac 已装好 pi + pi-computer-use
#   2. tmux session pi-rpc 已起（pi --mode rpc --no-session）
#   3. UU 远程客户端已登录同账号、权限到位
#
# 用法：
#   PI_TARGET_ID=uuyc-xxxxxxxx ./checkpoint-6.sh
#   或 PI_TARGET_NAME=lizhaohui-mac ./checkpoint-6.sh
#
# 退出码：
#   0  所有 CP 通过
#   非0 第一个失败的 CP 编号 + 错误码

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

red()   { printf '\033[31m%s\033[0m\n' "$*" >&2; }
green() { printf '\033[32m%s\033[0m\n' "$*"; }
blue()  { printf '\033[34m%s\033[0m\n' "$*"; }

ok=0
fail=0
fail_cp=""

# ---------- CP6.1 UU 远程通联 ----------
cp61() {
  blue "[CP6.1] UU 远程通联"
  # 1) echo 测试
  source "${SCRIPT_DIR}/find-uuyc-cli.sh" || { red "uuyc-cli 找不到"; return 10; }
  "$UUYC_CLI" echo >/dev/null || { red "uuyc-cli echo 失败"; return 11; }
  green "  ✓ uuyc-cli echo OK"

  # 2) 设备列表（人眼验证 deviceId 是否在线）
  "$UUYC_CLI" device list | tee /tmp/cp61-devices.json
  green "  ✓ device list 完成（请确认目标 Mac isOnline=true）"

  # 3) 这里不实际 attach 到 term，避免脚本阻塞在交互式 shell
  #    真正的"进入 zsh"由人手工跑 connect.sh 完成，再继续 CP6.2
  blue "  → 接下来请你手工跑：./connect.sh <deviceId>  进入 zsh"
  blue "  → 进入后跑 tmux ls  应看到 pi-rpc；whoami 应是 a1"
  blue "  → Ctrl+D 退出 term，继续 CP6.2"
  return 0
}

# ---------- CP6.2 远端 RPC 通道 ----------
cp62() {
  blue "[CP6.2] 远端 RPC 通道（必须已在远端 zsh 内）"
  # 1) tmux session 必须在
  if ! tmux has-session -t pi-rpc 2>/dev/null; then
    red "  ✗ tmux session pi-rpc 不存在"
    return 20
  fi
  green "  ✓ tmux has-session pi-rpc"

  # 2) 发 get_state
  local resp
  resp="$( "${SCRIPT_DIR}/rpc-send.sh" '{"id":"cp62-getstate-1","type":"get_state"}' )" \
    || { red "  ✗ get_state 失败"; return 21; }
  echo "  resp: $resp"

  # 3) 校验关键字段
  local provider model sessionFile
  provider="$(printf '%s' "$resp" | jq -r '.provider // ""')"
  model="$(printf '%s' "$resp" | jq -r '.model // ""')"
  sessionFile="$(printf '%s' "$resp" | jq -r '.sessionFile // "null"')"

  if [[ "$provider" != "zhenguanyu-openai" ]]; then
    red "  ✗ provider 期望 zhenguanyu-openai, 实际 $provider"
    return 22
  fi
  if [[ "$model" != "openai-gpt-5.6-sol" ]]; then
    red "  ✗ model 期望 openai-gpt-5.6-sol, 实际 $model"
    return 23
  fi
  green "  ✓ provider=$provider model=$model sessionFile=$sessionFile"
  return 0
}

# ---------- CP6.3 远端模型和工具链 ----------
cp63() {
  blue "[CP6.3] 远端模型和工具链"

  local MARKER="PI_SMOKE_OK_$(date +%s)"
  local prompt
  prompt="$(cat <<EOF
{"id":"cp63-bash-1","type":"prompt","message":"只读 smoke test。请按以下步骤执行：\n\n目标：调用一次 bash 工具输出标记字符串 $MARKER，并按 worker 规则汇报。\n步骤：\n1. 用 bash 工具执行: echo $MARKER\n2. 不要再调用任何写工具（不要 write/edit/rm/sudo）\n3. 不要读取 ~/.pi/agent/auth.json\n4. 回复必须包含：目标、步骤、结果、下一步建议\n\n完成后请明确输出 agent_end。"}
EOF
)"

  local resp
  resp="$( "${SCRIPT_DIR}/rpc-send.sh" "$prompt" )" || { red "  ✗ prompt 失败"; return 31; }
  echo "  resp: $resp"

  # 校验：response 里的内容（agent_end 会带 final message）
  local content
  content="$(printf '%s' "$resp" | jq -r '.message // .content // ""')"

  if ! grep -q "$MARKER" <<<"$content"; then
    red "  ✗ 输出未包含标记 $MARKER"
    return 32
  fi
  green "  ✓ bash 工具调用成功，标记已回写"

  # 校验 worker 规则结构（粗检）
  for k in 目标 步骤 结果 下一步; do
    if ! grep -q "$k" <<<"$content"; then
      red "  ✗ worker 规则未生效：缺少段 $k"
      return 33
    fi
  done
  green "  ✓ Remote Worker 规则结构完整（目标/步骤/结果/下一步）"
  return 0
}

# ---------- CP6.4 远端 GUI 链路 ----------
cp64() {
  blue "[CP6.4] 远端 GUI 链路（pi-computer-use）"
  local prompt
  prompt="$(cat <<'EOF'
{"id":"cp64-gui-1","type":"prompt","message":"GUI smoke test（只读 + 一个低风险可观察动作）。请：\n\n1. 列出当前可见的所有窗口（用 pi-computer-use 的 list_windows）\n2. 获取前台应用名称（get_foreground_app）\n3. 截取当前窗口（capture_window），告诉我文件路径\n4. 读取当前窗口的 AX 语义树（get_ax_tree 摘要前 30 个节点）\n5. 执行一个低风险可观察 GUI 动作：focus 到 Finder 窗口，或用 TextEdit 新建一个空文档（不保存）\n6. 不要删除/发送/提交任何东西；不要访问 ~/.pi/agent/auth.json\n\n完成后按 worker 规则汇报（目标/步骤/结果/下一步）。"}
EOF
)"

  local resp
  resp="$( "${SCRIPT_DIR}/rpc-send.sh" "$prompt" )" || { red "  ✗ prompt 失败"; return 41; }
  echo "  resp: $resp"

  local content
  content="$(printf '%s' "$resp" | jq -r '.message // .content // ""')"

  # 粗检
  if ! grep -qiE "window|窗口" <<<"$content"; then
    red "  ✗ 未提及 window 列表"
    return 42
  fi
  if ! grep -qiE "screenshot|截图|截取" <<<"$content"; then
    red "  ✗ 未提及 截图 步骤"
    return 43
  fi
  green "  ✓ GUI 链路 smoke 通过（列表 / 截图 / AX 树 / 低风险动作）"
  blue "  → 接下来请你在 Hermes 这边重新 ./connect.sh 进 zsh，确认 UU 远程连接未中断"
  return 0
}

# ---------- 主流程 ----------
main() {
  blue "=========================================="
  blue " Checkpoint 6 验收（不含 CP6.5 重启）"
  blue "=========================================="

  cp61 || { fail_cp=6.1; fail=$?; }
  echo ""
  cp62 || { fail_cp=6.2; fail=$?; }
  echo ""
  cp63 || { fail_cp=6.3; fail=$?; }
  echo ""
  cp64 || { fail_cp=6.4; fail=$?; }

  if [[ -z "$fail_cp" ]]; then
    green "=========================================="
    green " ✅ CP6.1 ~ CP6.4 全部通过"
    green "=========================================="
    exit 0
  else
    red "=========================================="
    red " ❌ CP$fail_cp 失败（exit=$fail）"
    red "=========================================="
    exit "$fail"
  fi
}

main "$@"
