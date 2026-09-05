#!/usr/bin/env bash
# find-uuyc-cli.sh — 在 macOS 主控端定位网易 UU 远程的 CLI 可执行文件
# 已知路径形态：
#   /Applications/UURemote.app/Contents/Helpers/uuyc-cli        (主控端 4.7+ 实测)
#   /Applications/UU远程.app/Contents/Helpers/uuyc-cli           (中文版)
#   /Applications/Netease/GameViewer.app/Contents/MacOS/uuyc-cli (旧版)
#   <UURemote.app>/Contents/Resources/bin/uuyc-cli              (Win 转译)
#
# 用法：source find-uuyc-cli.sh
#       echo "$UUYC_CLI"
# 或： ./find-uuyc-cli.sh        # 打印所有候选路径

set -euo pipefail

# 实际 macOS 主控端路径（2026-09 实测 Hermes 这台）：
#   /Applications/UURemote.app/Contents/Helpers/uuyc-cli
# 官方博客写的 C:\Program Files\NetEase\GameViewer\bin\uuyc-cli.exe 是 Windows 路径，
# Mac 包名常见有 UURemote / UU远程 / Netease/GameViewer 三种。
CANDIDATES=(
  "/Applications/UURemote.app/Contents/Helpers/uuyc-cli"
  "/Applications/UU远程.app/Contents/Helpers/uuyc-cli"
  "/Applications/Netease/GameViewer.app/Contents/MacOS/uuyc-cli"
  "/Applications/NetEase/GameViewer.app/Contents/MacOS/uuyc-cli"
)

# 兜底：全盘搜一次（限定 /Applications，深度 5）
if command -v find >/dev/null 2>&1; then
  while IFS= read -r p; do
    CANDIDATES+=("$p")
  done < <(find /Applications -maxdepth 5 -name "uuyc-cli*" -type f 2>/dev/null | head -10)
fi

FOUND=()
for c in "${CANDIDATES[@]}"; do
  if [[ -x "$c" ]]; then
    FOUND+=("$c")
  fi
done

if [[ ${#FOUND[@]} -eq 0 ]]; then
  echo "[find-uuyc-cli] NOT FOUND" >&2
  echo "[find-uuyc-cli] 候选路径：" >&2
  printf '  %s\n' "${CANDIDATES[@]}" >&2
  echo "[find-uuyc-cli] 确认已装网易 UU 远程 4.7.0+ 控制端？" >&2
  return 1 2>/dev/null || exit 1
fi

# 去重保序
printf '%s\n' "${FOUND[@]}" | awk '!seen[$0]++'

# 导出第一个供 source 使用
if [[ "${BASH_SOURCE[0]}" != "$0" ]]; then
  export UUYC_CLI="${FOUND[0]}"
fi
