#!/usr/bin/env bash
set -euo pipefail

# 在 Mac B 的目标用户登录 shell 中执行：
#   ./install-remote.sh /tmp/uu-pi-remote-package
# 脚本只接受已经通过 manifest 校验的目录，不在终端粘贴源码。

PACKAGE_DIR="${1:-}"
LABEL="com.uu.pi-bridge"
# 默认锁定当前登录用户；需要额外限制目标用户时可显式传入环境变量。
EXPECTED_USER="${UU_BRIDGE_EXPECTED_USER:-$(id -un)}"
PORT=7007
LIVE_BRIDGE="${HOME}/pi-bridge.py"
PLIST_PATH="${HOME}/Library/LaunchAgents/${LABEL}.plist"
STATE_ROOT="${HOME}/.local/state/uu-bridge"
RELEASE_ROOT="${HOME}/.local/share/uu-bridge/releases"
TIMESTAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP_DIR="${STATE_ROOT}/backups/${TIMESTAMP}"
GUI_DOMAIN="gui/$(id -u)"
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/uu-bridge-install.XXXXXX")"
SERVICE_WAS_LOADED=0
RPC_CHECK_TIMEOUT="${UU_BRIDGE_RPC_CHECK_TIMEOUT:-30}"

cleanup() {
    rm -rf "$TMP_DIR"
}
trap cleanup EXIT

die() {
    echo "[uu-install] ERROR: $*" >&2
    exit 1
}

wait_listener() {
    local port="$1"
    for _ in $(seq 1 100); do
        if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
            return 0
        fi
        sleep 0.05
    done
    return 1
}

rpc_check() {
    "$PYTHON_BIN" - "$1" "$RPC_CHECK_TIMEOUT" <<'PY'
import json
import socket
import sys
import uuid

port = int(sys.argv[1])
timeout = float(sys.argv[2])
request_id = "install-check-" + uuid.uuid4().hex
sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
sock.settimeout(timeout)
sock.sendall((json.dumps({"id": request_id, "type": "get_state"}) + "\n").encode())
buffer = b""
while True:
    chunk = sock.recv(4096)
    if not chunk:
        raise SystemExit("bridge closed before get_state")
    buffer += chunk
    while b"\n" in buffer:
        line, _, buffer = buffer.partition(b"\n")
        if not line.strip():
            continue
        event = json.loads(line.decode("utf-8"))
        if event.get("type") == "error":
            raise SystemExit("bridge error: " + str(event))
        if (event.get("type") == "response" and event.get("id") == request_id
                and event.get("command") == "get_state" and event.get("success") is True):
            print("GET_STATE_OK")
            sock.close()
            raise SystemExit(0)
PY
}

[[ -n "$PACKAGE_DIR" ]] || die "用法: install-remote.sh <已解压部署包目录>"
[[ -d "$PACKAGE_DIR" ]] || die "部署包目录不存在: $PACKAGE_DIR"
[[ "$(id -un)" == "$EXPECTED_USER" ]] || die "必须以 $EXPECTED_USER 用户安装，当前是 $(id -un)"
[[ "$HOME" == "/Users/$EXPECTED_USER" ]] || die "HOME 不是目标用户目录: $HOME"
[[ -f "$PACKAGE_DIR/manifest.sha256" ]] || die "缺少 manifest.sha256"

echo "[uu-install] package=$PACKAGE_DIR"
(
    cd "$PACKAGE_DIR"
    shasum -a 256 -c manifest.sha256
)
VERSION="$(tr -d '[:space:]' < "$PACKAGE_DIR/VERSION")"
[[ -n "$VERSION" ]] || die "VERSION 为空"

PYTHON_BIN="${PYTHON_BIN:-$(command -v python3 || true)}"
if [[ -z "${PI_BIN:-}" ]]; then
    PI_BIN="$(command -v pi || true)"
fi
if [[ -z "$PI_BIN" && -x "${HOME}/.pi/npm/bin/pi" ]]; then
    PI_BIN="${HOME}/.pi/npm/bin/pi"
fi
NODE_BIN="${NODE_BIN:-$(command -v node || true)}"
[[ -x "$PYTHON_BIN" ]] || die "找不到可执行 Python: ${PYTHON_BIN:-<empty>}"
[[ -x "$PI_BIN" ]] || die "找不到可执行 pi: $PI_BIN"
[[ -x "$NODE_BIN" ]] || die "找不到可执行 Node: ${NODE_BIN:-<empty>}"

echo "[uu-install] user=$(id -un) home=$HOME"
echo "[uu-install] python=$PYTHON_BIN"
echo "[uu-install] node=$NODE_BIN"
echo "[uu-install] pi=$PI_BIN"

"$PYTHON_BIN" -m py_compile "$PACKAGE_DIR/pi-bridge.py"
if command -v plutil >/dev/null 2>&1; then
    plutil -lint "$PACKAGE_DIR/com.uu.pi-bridge.plist.in"
fi

PI_DIR="$(dirname "$PI_BIN")"
NODE_DIR="$(dirname "$NODE_BIN")"
PATH_VALUE="${PI_DIR}:${NODE_DIR}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
STAGED_PLIST="$TMP_DIR/${LABEL}.plist"
"$PYTHON_BIN" - "$PACKAGE_DIR/com.uu.pi-bridge.plist.in" "$STAGED_PLIST" "$PYTHON_BIN" "$PI_BIN" "$HOME" "$NODE_BIN" "$PATH_VALUE" <<'PY'
from pathlib import Path
import sys

source, target, python_bin, pi_bin, home_dir, node_bin, path_value = sys.argv[1:]
text = Path(source).read_text(encoding="utf-8")
for key, value in {
    "PYTHON_BIN": python_bin,
    "PI_BIN": pi_bin,
    "HOME_DIR": home_dir,
    "NODE_BIN": node_bin,
    "PATH_VALUE": path_value,
}.items():
    text = text.replace("@@" + key + "@@", value)
if "@@" in text:
    raise SystemExit("plist 仍有未替换占位符")
Path(target).write_text(text, encoding="utf-8")
PY
if command -v plutil >/dev/null 2>&1; then
    plutil -lint "$STAGED_PLIST"
fi
chmod 600 "$STAGED_PLIST"

echo "[uu-install] staged preflight: direct get_state on a temporary port (timeout=${RPC_CHECK_TIMEOUT}s)"
PROBE_PORT="$($PYTHON_BIN -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"
PROBE_LOG="$TMP_DIR/staged-bridge.log"
PROBE_STDERR="$TMP_DIR/staged-pi.stderr.log"
PI_BRIDGE_HOST=127.0.0.1 \
PI_BRIDGE_PORT="$PROBE_PORT" \
PI_BRIDGE_CWD="$HOME" \
PI_BRIDGE_MAX_CONNECTIONS=2 \
PI_BRIDGE_PI_STDERR="$PROBE_STDERR" \
PI_BIN="$PI_BIN" \
    "$PYTHON_BIN" "$PACKAGE_DIR/pi-bridge.py" >"$PROBE_LOG" 2>&1 &
PROBE_PID=$!
probe_cleanup() {
    kill "$PROBE_PID" 2>/dev/null || true
    wait "$PROBE_PID" 2>/dev/null || true
}
trap 'probe_cleanup; cleanup' EXIT
wait_listener "$PROBE_PORT" || die "暂存 bridge 未监听端口，日志: $PROBE_LOG"
rpc_check "$PROBE_PORT"
probe_cleanup
trap cleanup EXIT

existing_pids="$(lsof -nP -tiTCP:${PORT} -sTCP:LISTEN 2>/dev/null || true)"
if [[ -n "$existing_pids" ]]; then
    while read -r pid; do
        [[ -n "$pid" ]] || continue
        command_line="$(ps -p "$pid" -o command= 2>/dev/null || true)"
        [[ "$command_line" == *"$LIVE_BRIDGE"* ]] || die "端口 $PORT 被非 UU bridge 进程占用 pid=$pid"
    done <<< "$existing_pids"
fi

if launchctl print "$GUI_DOMAIN/$LABEL" >/dev/null 2>&1; then
    SERVICE_WAS_LOADED=1
fi

mkdir -p "$BACKUP_DIR" "$RELEASE_ROOT/$VERSION" "$(dirname "$PLIST_PATH")"
printf 'version=%s\npython=%s\nnode=%s\npi=%s\n' "$VERSION" "$PYTHON_BIN" "$NODE_BIN" "$PI_BIN" > "$BACKUP_DIR/runtime.txt"
if [[ -e "$LIVE_BRIDGE" ]]; then
    cp -p "$LIVE_BRIDGE" "$BACKUP_DIR/pi-bridge.py"
fi
if [[ -e "$PLIST_PATH" ]]; then
    cp -p "$PLIST_PATH" "$BACKUP_DIR/${LABEL}.plist"
fi
echo "[uu-install] backup=$BACKUP_DIR"

cp "$PACKAGE_DIR/pi-bridge.py" "$RELEASE_ROOT/$VERSION/pi-bridge.py"
cp "$STAGED_PLIST" "$RELEASE_ROOT/$VERSION/${LABEL}.plist"
chmod 755 "$RELEASE_ROOT/$VERSION/pi-bridge.py"
chmod 600 "$RELEASE_ROOT/$VERSION/${LABEL}.plist"
"$PYTHON_BIN" -m py_compile "$RELEASE_ROOT/$VERSION/pi-bridge.py"

rollback() {
    echo "[uu-install] switching failed; restoring backup=$BACKUP_DIR" >&2
    if [[ -f "$BACKUP_DIR/pi-bridge.py" ]]; then
        cp -p "$BACKUP_DIR/pi-bridge.py" "$LIVE_BRIDGE"
    fi
    if [[ -f "$BACKUP_DIR/${LABEL}.plist" ]]; then
        cp -p "$BACKUP_DIR/${LABEL}.plist" "$PLIST_PATH"
    else
        cp -p "$RELEASE_ROOT/$VERSION/${LABEL}.plist" "$PLIST_PATH"
    fi
    launchctl bootout "$GUI_DOMAIN/$LABEL" >/dev/null 2>&1 || true
    launchctl bootstrap "$GUI_DOMAIN" "$PLIST_PATH" >/dev/null 2>&1 || true
    launchctl kickstart -k "$GUI_DOMAIN/$LABEL" >/dev/null 2>&1 || true
}

if [[ "$SERVICE_WAS_LOADED" == 1 ]]; then
    launchctl bootout "$GUI_DOMAIN/$LABEL" >/dev/null 2>&1 || die "无法停止旧 launchd 服务"
fi
if [[ -n "$existing_pids" ]]; then
    while read -r pid; do
        [[ -n "$pid" ]] || continue
        kill "$pid" 2>/dev/null || true
    done <<< "$existing_pids"
    for _ in $(seq 1 60); do
        if [[ -z "$(lsof -nP -tiTCP:${PORT} -sTCP:LISTEN 2>/dev/null || true)" ]]; then
            break
        fi
        sleep 0.05
    done
fi

if [[ -e "$LIVE_BRIDGE" ]]; then
    cp "$RELEASE_ROOT/$VERSION/pi-bridge.py" "$LIVE_BRIDGE.next"
    chmod 755 "$LIVE_BRIDGE.next"
    mv -f "$LIVE_BRIDGE.next" "$LIVE_BRIDGE"
else
    cp "$RELEASE_ROOT/$VERSION/pi-bridge.py" "$LIVE_BRIDGE"
    chmod 755 "$LIVE_BRIDGE"
fi
cp "$RELEASE_ROOT/$VERSION/${LABEL}.plist" "$PLIST_PATH.next"
chmod 600 "$PLIST_PATH.next"
mv -f "$PLIST_PATH.next" "$PLIST_PATH"

if [[ -n "$(lsof -nP -tiTCP:${PORT} -sTCP:LISTEN 2>/dev/null || true)" ]]; then
    rollback
    die "旧进程停止后端口 $PORT 仍被占用，已尝试回滚"
fi

launchctl bootstrap "$GUI_DOMAIN" "$PLIST_PATH" || { rollback; die "launchd bootstrap 失败，已尝试回滚"; }
launchctl kickstart -k "$GUI_DOMAIN/$LABEL" >/dev/null 2>&1 || true
wait_listener "$PORT" || { rollback; die "7007 未在切换后监听，已尝试回滚"; }
rpc_check "$PORT" || { rollback; die "live get_state 失败，已尝试回滚"; }

echo "[uu-install] INSTALLED version=$VERSION"
echo "[uu-install] backup=$BACKUP_DIR"
echo "[uu-install] service=$GUI_DOMAIN/$LABEL"
echo "[uu-install] listener=127.0.0.1:$PORT"
