#!/usr/bin/env bash
# post-auth-check.sh — 授权 UU 辅助功能 + 屏幕录制后跑这个
# 用法：./post-auth-check.sh
# 期望：term 进 zsh 后 whoami=a1

set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/find-uuyc-cli.sh"

TARGET_ID="$(cat /tmp/cp61-target-id 2>/dev/null || "$UUYC_CLI" device list | jq -r '.data.devices[] | select(.deviceName | contains("lizhaohui")) | .deviceId')"

echo "==== 1) echo + device list ===="
"$UUYC_CLI" echo
"$UUYC_CLI" device list | jq '.data.devices[] | {deviceId, deviceName, isOnline, platform}'

echo ""
echo "==== 2) 发起 term 连接（前台 PTY，输入密码后进入 zsh） ===="
echo "  如果 prompt 要密码，请输 a1 的 Mac 系统密码"
echo "  密码验证后会直接进入 zsh，看到 a1@... 提示符"
echo "  在那个 zsh 里 Ctrl+D 退出 term"
echo ""
exec "$UUYC_CLI" term "$TARGET_ID"
