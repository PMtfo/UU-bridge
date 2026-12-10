#!/usr/bin/env bash
set -euo pipefail

# 在发起任务的目标用户 shell 中执行：
#   ./install-client.sh <controller|lz-mini|en-air|zh-air> <已解压部署包目录>

ROLE="${1:-}"
PACKAGE_DIR="${2:-}"
EXPECTED_USER="${UU_BRIDGE_EXPECTED_USER:-$(id -un)}"
STATE_ROOT="${HOME}/.local/state/uu-bridge"
CLIENT_ROOT="${HOME}/.local/share/uu-bridge/client"
CONFIG_PATH="${HOME}/.config/uu-bridge/targets.json"
TIMESTAMP="$(date +%Y%m%d-%H%M%S)"

die() {
    echo "[uu-client-install] ERROR: $*" >&2
    exit 1
}

[[ -n "$ROLE" ]] || die "用法: install-client.sh <role> <已解压部署包目录>"
[[ "$ROLE" =~ ^[A-Za-z0-9._-]+$ ]] || die "角色名只能包含字母、数字、点、下划线、短横线"
[[ -n "$PACKAGE_DIR" ]] || die "用法: install-client.sh <role> <已解压部署包目录>"
[[ -d "$PACKAGE_DIR" ]] || die "部署包目录不存在: $PACKAGE_DIR"
[[ -f "$PACKAGE_DIR/configs/targets.${ROLE}.json" ]] || die "部署包中没有角色配置: configs/targets.${ROLE}.json"
[[ "$(id -un)" == "$EXPECTED_USER" ]] || die "必须以 $EXPECTED_USER 用户安装，当前是 $(id -un)"
[[ "$HOME" == "/Users/$EXPECTED_USER" ]] || die "HOME 不是目标用户目录: $HOME"
[[ -f "$PACKAGE_DIR/manifest.sha256" ]] || die "缺少 manifest.sha256"

(
    cd "$PACKAGE_DIR"
    shasum -a 256 -c manifest.sha256
)

VERSION="$(tr -d '[:space:]' < "$PACKAGE_DIR/VERSION")"
[[ -n "$VERSION" ]] || die "VERSION 为空"
PYTHON_BIN="${PYTHON_BIN:-$(command -v python3 || true)}"
[[ -x "$PYTHON_BIN" ]] || die "找不到可执行 Python: ${PYTHON_BIN:-<empty>}"
for file in uu-task.py uu-flow.py "configs/targets.${ROLE}.json"; do
    [[ -f "$PACKAGE_DIR/$file" ]] || die "部署包缺少 $file"
done
"$PYTHON_BIN" -m py_compile "$PACKAGE_DIR/uu-task.py" "$PACKAGE_DIR/uu-flow.py"

"$PYTHON_BIN" - "$PACKAGE_DIR/configs/targets.${ROLE}.json" "$ROLE" <<'PY'
import json
import sys

path, role = sys.argv[1:]
with open(path, encoding="utf-8") as handle:
    document = json.load(handle)
if document.get("version") != 1 or document.get("self") != role:
    raise SystemExit("目标配置 version/self 不匹配")
targets = document.get("targets")
if not isinstance(targets, dict) or role in targets:
    raise SystemExit("目标配置 targets 无效或包含 self")
for alias, entry in targets.items():
    if (
        not isinstance(entry, dict)
        or not isinstance(entry.get("device_id"), str)
        or not entry["device_id"].strip()
        or not isinstance(entry.get("host"), str)
        or not entry["host"].strip()
        or isinstance(entry.get("port"), bool)
        or not isinstance(entry.get("port"), int)
        or not 1 <= entry["port"] <= 65535
    ):
        raise SystemExit("目标配置无效: " + str(alias))
PY

mkdir -p "$CLIENT_ROOT/$VERSION" "$(dirname "$CONFIG_PATH")" "$HOME/.local/bin"
if [[ -e "$CONFIG_PATH" ]]; then
    BACKUP_DIR="$STATE_ROOT/backups/client-$TIMESTAMP"
    mkdir -p "$BACKUP_DIR"
    cp -p "$CONFIG_PATH" "$BACKUP_DIR/targets.json"
    echo "[uu-client-install] config_backup=$BACKUP_DIR"
fi

cp "$PACKAGE_DIR/uu-task.py" "$CLIENT_ROOT/$VERSION/uu-task.py"
cp "$PACKAGE_DIR/uu-flow.py" "$CLIENT_ROOT/$VERSION/uu-flow.py"
chmod 755 "$CLIENT_ROOT/$VERSION/uu-task.py" "$CLIENT_ROOT/$VERSION/uu-flow.py"
cp "$PACKAGE_DIR/configs/targets.${ROLE}.json" "$CONFIG_PATH.next"
chmod 600 "$CONFIG_PATH.next"
mv -f "$CONFIG_PATH.next" "$CONFIG_PATH"

for command in uu-task.py uu-flow.py; do
    link="$HOME/.local/bin/$command"
    target="$CLIENT_ROOT/$VERSION/$command"
    if [[ -e "$link" && ! -L "$link" ]]; then
        die "$link 已存在且不是 uu-bridge 管理的链接"
    fi
    if [[ -L "$link" ]]; then
        existing="$(readlink "$link" || true)"
        [[ "$existing" == "$CLIENT_ROOT"/* ]] || die "$link 指向非 uu-bridge 路径"
    fi
    ln -sfn "$target" "$link"
done

echo "[uu-client-install] INSTALLED role=$ROLE version=$VERSION"
echo "[uu-client-install] client=$CLIENT_ROOT/$VERSION"
echo "[uu-client-install] config=$CONFIG_PATH"
