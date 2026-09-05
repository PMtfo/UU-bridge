#!/bin/bash
# fix-osascript-tcc.sh — 尝试用 AppleScript 让 Terminal.app 帮我们授权 Hermes 的 osascript
# 原理：Terminal.app 有辅助功能权限，可以用它跑一个 osascript，把 Hermes 加入 TCC
# 但 TCC 授权不能程序化添加（Apple 安全设计），此脚本只能诊断

echo "==== 1. Hermes 是否在辅助功能列表（通过 Terminal 的 osascript 查） ===="
# 这个必须在 Terminal.app 里跑才有效，Hermes 里跑会被拒
cat <<'AS'
tell application "System Events"
    set tccList to {}
    try
        set tccList to (get name of every process whose background only is false)
    end try
    return tccList
end tell
AS
echo ""
echo "==== 2. 提示 ===="
echo "系统设计上，无法用命令行把 app 加入 TCC 辅助功能列表（除非有 MDM 配置）"
echo "唯一可靠路径：在 系统设置 → 隐私与安全性 → 辅助功能 里手动加"
echo ""
echo "==== 3. osascript 的替代方案 ===="
echo "macOS 26 下，osascript 不是唯一能控制 GUI 的方式。"
echo "UU 远程 GUI 内嵌终端（Electron WebKit），无法用 AppleScript 控制。"