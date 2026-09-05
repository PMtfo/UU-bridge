#!/usr/bin/env bash
# connect.sh — 一行建立 UU 远程终端连接到目标 Mac（lizhaohui 的 a1）
#
# 用法：
#   ./connect.sh                       # 走默认环境变量 / 内置默认值
#   ./connect.sh <deviceId>            # 指定 deviceId 直接连
#   PI_TARGET_NAME=lizhaohui-mac ./connect.sh   # 按设备名连
#
# 环境变量：
#   PI_TARGET_ID    deviceId（可选）
#   PI_TARGET_NAME  设备名（可选，备选）
#   PI_SHELL        shell 类型（默认 zsh）
#
# 通道说明：
#   uuyc-cli term 是 UU 远程的官方"无桌面终端通道"，走网易中继，
#   对端是 lizhaohui Mac 上 a1 的 zsh（需要输入一次系统密码）。
#   本脚本不引入任何对外 socket——所有流量都经 uuyc-cli 中转。

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=find-uuyc-cli.sh
source "${SCRIPT_DIR}/find-uuyc-cli.sh"

TARGET_ID="${PI_TARGET_ID:-${1:-}}"
TARGET_NAME="${PI_TARGET_NAME:-}"
SHELL_TYPE="${PI_SHELL:-zsh}"

echo "[connect] uuyc-cli = $UUYC_CLI"
"$UUYC_CLI" version || true
echo "[connect] echo test..."
"$UUYC_CLI" echo || { echo "[connect] FAIL: echo 测试未通过" >&2; exit 2; }

if [[ -z "$TARGET_ID" && -z "$TARGET_NAME" ]]; then
  echo "[connect] 未指定 deviceId，先列设备："
  "$UUYC_CLI" device list
  echo ""
  echo "[connect] 用法： $0 <deviceId>     或     PI_TARGET_NAME=<name> $0"
  exit 0
fi

# macOS 主控端的真实语法：uuyc-cli term <deviceId>   或   uuyc-cli term open <deviceId>
# （官方博客写的 --device-id / --shell 是 Windows 版或旧版，Mac 上不存在）
# shell 类型由被控端 a1 的 zsh 决定，不由 CLI 指定。
if [[ -n "$TARGET_ID" ]]; then
  echo "[connect] 发起远程终端连接 deviceId=$TARGET_ID（shell 由被控端决定，期望 zsh）"
  exec "$UUYC_CLI" term "$TARGET_ID"
else
  echo "[connect] 发起远程终端连接 deviceName=$TARGET_NAME（--m 模糊匹配）"
  exec "$UUYC_CLI" term --m "$TARGET_NAME"
fi
