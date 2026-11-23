#!/usr/bin/env bash
# uu-skill/install.sh — 一键安装 UU-bridge（已在多台机器上实战验证）
#
# 设计目标：把「skill + 运行时 + 保活」一次装好，且不依赖 launchd。
#
# 用法：
#   # 装 skill（所有机器都要）
#   ./install.sh skill
#
#   # 装 bridge 端（被调用的机器）
#   ./install.sh bridge --role work-imac [--dir ~/Documents/pi] [--keepalive]
#
#   # 装 client 端（发起调用的机器）
#   ./install.sh client --role lz-mini
#
#   # 装全部 + 启用直连转发
#   ./install.sh all --role work-imac --fwd-port 17004
#
#   # 体检
#   ./install.sh --check [--dir <bridge 目录>]
#
# 关键设计（来自实战踩坑）：
#   1. **默认用保活脚本，不用 launchd**
#      launchd 启动的进程 PATH 被重置为 /usr/bin:/bin:/usr/sbin:/sbin，
#      plist 里的 EnvironmentVariables.PATH 不生效，pi 的
#      #!/usr/bin/env node 找不到 node 而静默失败。
#      某些机器 launchctl 更完全不可用（bootstrap 报 error 5）。
#   2. **角色名自由**，不再限定固定的四个。
#   3. **bridge 安装目录可指定**，不强制 ~/。
#   4. **支持直连转发**（同内网时比 UU 映射更快）。
set -uo pipefail

VERSION_FILE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/VERSION"
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

BRIDGE_PORT=7007
DAEMON_PORT=17650
FWD_PORT=17004

# ---------- 输出 ----------
c_ok()   { printf '\033[32m✓\033[0m %s\n' "$*"; }
c_warn() { printf '\033[33m!\033[0m %s\n' "$*"; }
c_err()  { printf '\033[31m✗\033[0m %s\n' "$*" >&2; }
c_info() { printf '  %s\n' "$*"; }

die() { c_err "$*"; exit 1; }

# ---------- 参数解析 ----------
CMD="${1:-}"; shift || true
ROLE=""
MODE=""
BRIDGE_DIR="$HOME"
USE_KEEPALIVE=1        # 默认保活（不用 launchd）
FWD_PORT_ARG=""
FORCE=0

while [ $# -gt 0 ]; do
  case "$1" in
    --role)      ROLE="$2"; shift 2 ;;
    --dir)       BRIDGE_DIR="$2"; shift 2 ;;
    --fwd-port)  FWD_PORT_ARG="$2"; shift 2 ;;
    --launchd)   USE_KEEPALIVE=0; shift ;;
    --keepalive) USE_KEEPALIVE=1; shift ;;
    --force)     FORCE=1; shift ;;
    *)           die "未知参数: $1" ;;
  esac
done

# ---------- 体检 ----------
do_check() {
  echo "======== UU-bridge 体检 ========"
  echo
  echo "[环境]"
  c_info "user: $(id -un)  home: $HOME"
  c_info "pi:   $(command -v pi || echo 'MISSING')"
  if command -v pi >/dev/null; then
    local pibin; pibin="$(command -v pi)"
    c_info "node used by pi: $(head -1 "$pibin" 2>/dev/null)"
    c_info "which node:      $(command -v node || echo 'MISSING')"
    [ -x "${pibin}" ] && c_ok "pi 可执行" || c_err "pi 不可执行"
  else
    c_err "pi 未安装或不在 PATH —— bridge 无法工作"
  fi
  c_info "python: $(command -v python3 || echo MISSING)"
  echo
  echo "[bridge 文件]"
  local found=0 seen=""
  # 去重（$BRIDGE_DIR 默认就是 $HOME，会与下一项重复）
  for p in "$BRIDGE_DIR/pi-bridge.py" "$HOME/Documents/pi/pi-bridge.py"; do
    [ -f "$p" ] || continue
    # 已输出过同 inode 就跳过
    case " $seen " in *" $(cd "$(dirname "$p")" && pwd)/$(basename "$p") "*) continue ;; esac
    seen="$seen $(cd "$(dirname "$p")" && pwd)/$(basename "$p")"
    c_ok "$p"; found=1
    c_info "  sha256: $(shasum -a 256 "$p" 2>/dev/null | cut -c1-16)"
  done
  [ "$found" = 0 ] && c_warn "未找到 pi-bridge.py（bridge 端才需要）"
  echo
  echo "[服务]"
  if lsof -nP -iTCP:${BRIDGE_PORT} -sTCP:LISTEN >/dev/null 2>&1; then
    c_ok "port ${BRIDGE_PORT} 监听中"
    lsof -nP -iTCP:${BRIDGE_PORT} -sTCP:LISTEN | tail -1 | sed 's/^/    /'
  else
    c_warn "port ${BRIDGE_PORT} 未监听（bridge 未运行）"
  fi
  for p in $DAEMON_PORT $FWD_PORT; do
    lsof -nP -iTCP:"$p" -sTCP:LISTEN >/dev/null 2>&1 && c_ok "port $p 监听中" || c_info "port $p 未监听"
  done
  echo
  echo "[launchd]"
  if launchctl list 2>/dev/null | grep -q uu-bridge; then
    c_ok "com.uu.pi-bridge 已加载"
  else
    c_info "未通过 launchd 加载（用保活脚本属正常）"
  fi
  # launchctl 可用性探测
  local probe="/tmp/uu-launchctl-probe-$$.plist"
  cat > "$probe" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>uu.probe.$$</string>
<key>ProgramArguments</key><array><string>/bin/echo</string><string>ok</string></array>
<key>RunAtLoad</key><true/>
</dict></plist>
PLIST
  if launchctl bootstrap "gui/$(id -u)" "$probe" 2>/dev/null; then
    c_ok "launchctl 可用"
    launchctl bootout "gui/$(id -u)/uu.probe.$$" 2>/dev/null
  else
    c_warn "launchctl 不可用（bootstrap 失败）—— 必须用保活脚本"
  fi
  rm -f "$probe"
  echo
  echo "[保活]"
  for s in "$HOME/Documents/pi/imac-standalone-keepalive.sh" "$HOME/uu-services.sh" "$HOME/Documents/pi/uu-services.sh"; do
    [ -x "$s" ] && c_ok "$s"
  done
  local ka
  ka=$(pgrep -f 'standalone-keepalive|uu-services' 2>/dev/null | head -1)
  [ -n "$ka" ] && c_ok "保活进程运行中 (pid $ka)" || c_info "无保活进程在跑"
  echo
  echo "[skill]"
  for d in "$HOME/.agents/skills/uu-bridge-skill" "$HOME/.claude/skills/uu-bridge-skill" "$HOME/.codex/skills/uu-bridge-skill"; do
    [ -e "$d" ] && c_ok "$d" || c_info "$d 不存在"
  done
  for d in "$HOME/.agents/skills/uu-backup-skill" "$HOME/.claude/skills/uu-backup-skill" "$HOME/.codex/skills/uu-backup-skill"; do
    [ -e "$d" ] && c_ok "$d" || c_info "$d 不存在"
  done
  echo
  echo "=============================="
}

# ---------- 装 skill ----------
install_skill() {
  local dest_root="${1:-$HOME/.agents/skills}"
  local dest="$dest_root/uu-bridge-skill"
  mkdir -p "$dest/references"

  # 优先用仓库内的 docs/（真源），否则用本目录自带的副本
  local src=""
  for cand in "$SELF_DIR/skill/SKILL.md" "$SELF_DIR/docs/uu-bridge-skill.md" "$SELF_DIR/../docs/uu-bridge-skill.md"; do
    [ -f "$cand" ] && { src="$cand"; break; }
  done
  [ -n "$src" ] || die "找不到 SKILL.md 源文件（期望 skill/SKILL.md 或 docs/uu-bridge-skill.md）"

  cp "$src" "$dest/SKILL.md"
  c_ok "SKILL.md → $dest/SKILL.md"

  # references
  local refsrc=""
  for cand in "$SELF_DIR/skill/references" "$SELF_DIR/docs/references" "$SELF_DIR/../docs/references"; do
    [ -d "$cand" ] && { refsrc="$cand"; break; }
  done
  if [ -n "$refsrc" ]; then
    for f in "$refsrc"/*.md; do
      [ -f "$f" ] && cp "$f" "$dest/references/" && c_ok "  $(basename "$f")"
    done
  else
    c_warn "未找到 references/（skill 仍可用，但缺排障与实战经验文档）"
  fi

  # 安装独立的备份分支应用，避免跟随 parent Skill 的入口而误触发
  local backup_src="$SELF_DIR/skill/uu-backup-skill"
  local backup_dest="$dest_root/uu-backup-skill"
  if [ -f "$backup_src/SKILL.md" ]; then
    if [ -L "$backup_dest" ]; then
      local source_real dest_real
      source_real="$(cd "$backup_src" && pwd)"
      dest_real="$(cd "$backup_dest" && pwd)"
      if [ "$source_real" = "$dest_real" ]; then
        c_ok "uu-backup-skill 已指向当前源码"
      else
        c_warn "保留已有 uu-backup-skill 软链：$backup_dest"
      fi
    else
      mkdir -p "$backup_dest"
      cp -R "$backup_src/." "$backup_dest/"
      c_ok "uu-backup-skill → $backup_dest"
    fi
  else
    c_warn "未找到 skill/uu-backup-skill/（跳过备份分支应用）"
  fi

  # 建软链（claude / codex）
  for d in "$HOME/.claude/skills" "$HOME/.codex/skills"; do
    mkdir -p "$d"
    ln -sfn "$dest" "$d/uu-bridge-skill" 2>/dev/null && c_ok "  软链 $d/uu-bridge-skill"
    if [ -e "$backup_dest" ]; then
      ln -sfn "$backup_dest" "$d/uu-backup-skill" 2>/dev/null && c_ok "  软链 $d/uu-backup-skill"
    fi
  done
}

# ---------- 装 bridge ----------
install_bridge() {
  [ -n "$ROLE" ] || die "bridge 模式需要 --role <名字>"

  local target="$BRIDGE_DIR/pi-bridge.py"
  mkdir -p "$BRIDGE_DIR"

  local src=""
  for cand in "$SELF_DIR/pi-bridge.py" "$SELF_DIR/../pi-bridge.py"; do
    [ -f "$cand" ] && { src="$cand"; break; }
  done
  [ -n "$src" ] || die "找不到 pi-bridge.py 源文件"

  if [ -f "$target" ] && [ "$FORCE" != 1 ]; then
    local old new
    old=$(shasum -a 256 "$target" | cut -d' ' -f1)
    new=$(shasum -a 256 "$src" | cut -d' ' -f1)
    if [ "$old" = "$new" ]; then
      c_ok "pi-bridge.py 已是最新（sha256 一致）"
    else
      local ts; ts=$(date +%Y%m%d-%H%M%S)
      cp "$target" "$target.bak.$ts"
      cp "$src" "$target"
      c_ok "pi-bridge.py 已更新（旧版备份为 .bak.$ts）"
    fi
  else
    cp "$src" "$target"
    c_ok "pi-bridge.py → $target"
  fi
  chmod +x "$target"

  # 检查 pi
  local pibin
  pibin="$(command -v pi || true)"
  [ -z "$pibin" ] && [ -x "$HOME/.pi/npm/bin/pi" ] && pibin="$HOME/.pi/npm/bin/pi"
  if [ -z "$pibin" ]; then
    c_warn "未找到 pi，bridge 启动后 pi 子进程会失败"
    c_info "  安装：npm install --prefix ~/.pi/npm @earendil-works/pi-coding-agent"
  else
    c_ok "pi: $pibin"
  fi

  # 启动脚本
  write_bridge_starter "$target" "$pibin"
}

write_bridge_starter() {
  local bridge="$1" pibin="$2"
  local starter="$BRIDGE_DIR/uu-bridge-start.sh"
  cat > "$starter" <<EOF
#!/usr/bin/env bash
# uu-bridge-start.sh — 用用户会话进程启动 bridge（不要用 launchd）
#
# 原因：launchd 启动的进程 PATH 被重置为 /usr/bin:/bin:/usr/sbin:/sbin，
# plist 里的 EnvironmentVariables.PATH 不生效，pi 的 #!/usr/bin/env node
# 找不到 node 而静默失败（stderr 为空，极难排查）。
set -uo pipefail

BRIDGE_PY="$bridge"
BRIDGE_PORT="${BRIDGE_PORT:-$BRIDGE_PORT}"
PI_BIN="${PI_BIN:-$pibin}"

if lsof -nP -iTCP:"\$BRIDGE_PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "[uu] bridge 已在 \$BRIDGE_PORT 监听"
  exit 0
fi

[ -f "\$BRIDGE_PY" ] || { echo "[uu] 找不到 \$BRIDGE_PY" >&2; exit 1; }
[ -x "\$PI_BIN" ] || { echo "[uu] PI_BIN 不可执行：\$PI_BIN" >&2; exit 1; }

cd "\$(dirname "\$BRIDGE_PY")" || exit 1
PI_BIN="\$PI_BIN" \\
PI_BRIDGE_PORT="\$BRIDGE_PORT" \\
PI_BRIDGE_HOST=127.0.0.1 \\
PI_BRIDGE_PI_STDERR=/tmp/pi-bridge-pi.stderr.log \\
  nohup /usr/bin/python3 "\$BRIDGE_PY" > /tmp/pi-bridge.log 2>&1 &

sleep 3
if lsof -nP -iTCP:"\$BRIDGE_PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "[uu] bridge 已启动（\$BRIDGE_PORT）"
else
  echo "[uu] bridge 启动失败，日志尾部：" >&2
  tail -20 /tmp/pi-bridge.log >&2
  exit 1
fi
EOF
  chmod +x "$starter"
  c_ok "启动脚本 → $starter"

  # 保活脚本
  local ka="$BRIDGE_DIR/uu-keepalive.sh"
  cat > "$ka" <<EOF
#!/usr/bin/env bash
# uu-keepalive.sh — 保活 bridge（以及可选的转发器与企微 daemon）
#
# 为什么不用 launchd：
#   1. launchd 启动的进程 PATH 被重置，pi 的 #!/usr/bin/env node 找不到 node
#   2. 某些机器 launchctl 完全不可用（bootstrap 报 error 5）
set -uo pipefail

BRIDGE_PORT=$BRIDGE_PORT
FWD_PORT=$FWD_PORT
DAEMON_PORT=$DAEMON_PORT
INTERVAL=\${UU_KEEPALIVE_INTERVAL:-30}
LOG=/tmp/uu-keepalive.log

KEEPALIVE_FWD="\${KEEPALIVE_FWD:-0}"
KEEPALIVE_DAEMON="\${KEEPALIVE_DAEMON:-0}"

log() { echo "[\$(date '+%F %T')] \$*" >> "\$LOG"; }
log "=== keepalive start pid=\$\$ (fwd=\$KEEPALIVE_FWD daemon=\$KEEPALIVE_DAEMON) ==="

while true; do
  if ! lsof -nP -iTCP:\$BRIDGE_PORT -sTCP:LISTEN >/dev/null 2>&1; then
    log "bridge 掉线，重启"
    bash "$starter" >> "\$LOG" 2>&1
  fi
  if [ "\$KEEPALIVE_FWD" = "1" ] && ! lsof -nP -iTCP:\$FWD_PORT -sTCP:LISTEN >/dev/null 2>&1; then
    if [ -f "$BRIDGE_DIR/uu-fwd.py" ]; then
      log "fwd 掉线，重启"
      nohup /usr/bin/python3 "$BRIDGE_DIR/uu-fwd.py" >> /tmp/uu-fwd.log 2>&1 &
    fi
  fi
  if [ "\$KEEPALIVE_DAEMON" = "1" ] && ! lsof -nP -iTCP:\$DAEMON_PORT -sTCP:LISTEN >/dev/null 2>&1; then
    _dm="\$HOME/Documents/ChatGPT/Agent/wecom-report/daemon.mjs"
    if [ -f "\$_dm" ]; then
      log "wecom daemon 掉线，重启"
      ( cd "\$(dirname "\$_dm")" && WECOM_DAEMON_PORT=\$DAEMON_PORT \\
        nohup /usr/local/bin/node "\$_dm" >> /tmp/wecom-daemon.log 2>&1 & )
    fi
  fi
  sleep "\$INTERVAL"
done
EOF
  chmod +x "$ka"
  c_ok "保活脚本 → $ka"

  # 启动
  echo
  c_info "启动 bridge…"
  bash "$starter"
  if [ "$USE_KEEPALIVE" = 1 ]; then
    if pgrep -f "uu-keepalive.sh" >/dev/null 2>&1; then
      c_ok "保活已在运行"
    else
      nohup bash "$ka" >/dev/null 2>&1 &
      sleep 1
      c_ok "保活已启动"
    fi
  else
    c_warn "按 --launchd 要求跳过保活（注意：launchd 启动 bridge 会失败）"
  fi
}

# ---------- 装 client ----------
install_client() {
  [ -n "$ROLE" ] || die "client 模式需要 --role <名字>"

  local cli_dir="$HOME/.local/share/uu-bridge/client"
  local ver
  ver=$( [ -f "$VERSION_FILE" ] && tr -d '[:space:]' < "$VERSION_FILE" || echo "unknown" )
  local dest="$cli_dir/$ver"
  mkdir -p "$dest"

  for f in uu-task.py uu-flow.py; do
    local src=""
    for cand in "$SELF_DIR/$f" "$SELF_DIR/../$f"; do
      [ -f "$cand" ] && { src="$cand"; break; }
    done
    [ -n "$src" ] || { c_warn "找不到 $f，跳过"; continue; }
    cp "$src" "$dest/$f"
    chmod +x "$dest/$f"
    mkdir -p "$HOME/.local/bin"
    ln -sfn "$dest/$f" "$HOME/.local/bin/$f"
    c_ok "$f → ~/.local/bin/$f"
  done

  # 目标配置
  local cfg="$HOME/.config/uu-bridge/targets.json"
  mkdir -p "$(dirname "$cfg")"
  if [ -f "$cfg" ] && [ "$FORCE" != 1 ]; then
    # 已有配置：检查 self 是否与本次 role 一致
    local cur_self
    cur_self=$(python3 -c "import json;print(json.load(open('$cfg')).get('self',''))" 2>/dev/null || echo "")
    if [ "$cur_self" = "$ROLE" ]; then
      c_ok "targets.json 已存在且 self=$ROLE"
    else
      c_warn "已有 targets.json 的 self=$cur_self，与本次 --role $ROLE 不一致"
      c_info "  保留原配置（用 --force 覆盖）"
      c_info "  如需改角色：python3 -c \"import json;p='$cfg';d=json.load(open(p));d['self']='$ROLE';json.dump(d,open(p,'w'),indent=2)\""
    fi
  else
    local tmpl=""
    for cand in "$SELF_DIR/configs/targets.$ROLE.json" "$SELF_DIR/../configs/targets.$ROLE.json"; do
      [ -f "$cand" ] && { tmpl="$cand"; break; }
    done
    if [ -n "$tmpl" ]; then
      cp "$tmpl" "$cfg"; chmod 600 "$cfg"
      c_ok "targets.json（来自 configs/targets.$ROLE.json）"
    else
      # 无模板 → 生成骨架
      cat > "$cfg" <<JSON
{
  "version": 1,
  "self": "$ROLE",
  "self_device_name": "$(scutil --get ComputerName 2>/dev/null || hostname)",
  "targets": {}
}
JSON
      chmod 600 "$cfg"
      c_warn "已生成 targets.json 骨架，需手工填入目标和本地映射端口"
      c_info "  $cfg"
    fi
  fi
}

# ---------- 装转发器（直连模式） ----------
install_fwd() {
  local port="${FWD_PORT_ARG:-$FWD_PORT}"
  local dest="$BRIDGE_DIR/uu-fwd.py"
  cat > "$dest" <<EOF
#!/usr/bin/env python3
"""uu-fwd.py — 把 bridge 暴露到局域网（同内网直连用的转发器）。

listen 0.0.0.0:$port → 127.0.0.1:$BRIDGE_PORT

为什么需要它：
  UU 端口映射需要在图形界面手工配置，无 CLI。
  两台机器同处一个内网时，用这个转发器 + 直连 RPC 更快（实测 0.9s）
  且省掉 GUI 配置。

风险：直连没有 UU 的身份校验，任何能访问该端口的进程都能驱动远端 pi。
      仅限受信内网。
"""
import socket
import threading
import sys

LISTEN_HOST = "0.0.0.0"
LISTEN_PORT = $port
TARGET_HOST = "127.0.0.1"
TARGET_PORT = $BRIDGE_PORT


def pipe(src, dst):
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def handle(client, addr):
    try:
        upstream = socket.create_connection((TARGET_HOST, TARGET_PORT), timeout=10)
    except OSError as exc:
        print(f"connect failed for {addr}: {exc}", file=sys.stderr)
        client.close()
        return
    t1 = threading.Thread(target=pipe, args=(client, upstream), daemon=True)
    t2 = threading.Thread(target=pipe, args=(upstream, client), daemon=True)
    t1.start(); t2.start(); t1.join(); t2.join()
    client.close(); upstream.close()


def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((LISTEN_HOST, LISTEN_PORT))
    srv.listen(16)
    print(f"forwarding {LISTEN_HOST}:{LISTEN_PORT} -> {TARGET_HOST}:{TARGET_PORT}", flush=True)
    while True:
        try:
            client, addr = srv.accept()
        except OSError:
            break
        threading.Thread(target=handle, args=(client, addr), daemon=True).start()


if __name__ == "__main__":
    main()
EOF
  chmod +x "$dest"
  c_ok "转发器 → $dest (0.0.0.0:$port → 127.0.0.1:$BRIDGE_PORT)"

  if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    c_info "端口 $port 已在监听"
  else
    nohup /usr/bin/python3 "$dest" > /tmp/uu-fwd.log 2>&1 &
    sleep 2
    if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
      c_ok "转发器已启动"
    else
      c_warn "转发器启动失败，见 /tmp/uu-fwd.log"
    fi
  fi
  c_info "保活转发器：KEEPALIVE_FWD=1 bash $BRIDGE_DIR/uu-keepalive.sh"
}

# ---------- 主分发 ----------
echo "======== UU-bridge 安装器 ========"
echo

case "$CMD" in
  skill)
    install_skill "$HOME/.agents/skills"
    ;;
  bridge)
    install_bridge
    [ -n "$FWD_PORT_ARG" ] && install_fwd
    ;;
  client)
    install_client
    ;;
  all)
    install_skill "$HOME/.agents/skills"
    echo
    install_bridge
    [ -n "$FWD_PORT_ARG" ] && install_fwd
    echo
    install_client
    ;;
  --check|check)
    do_check
    exit 0
    ;;
  ""|help|-h|--help)
    sed -n '2,30p' "$0" | sed 's/^# \?//'
    exit 0
    ;;
  *)
    die "未知命令：$CMD（可用：skill / bridge / client / all / --check）"
    ;;
esac

echo
echo "======== 完成 ========"
echo
echo "后续："
echo "  体检：        bash $0 --check --dir $BRIDGE_DIR"
echo "  直连测试：    python3 -c \"import socket;s=socket.create_connection(('<目标IP>',$FWD_PORT));s.sendall(b'{\\\"id\\\":\\\"t\\\",\\\"type\\\":\\\"get_state\\\"}\\n');print(s.recv(4096)[:200])\""
echo "  用 uu-task：  uu-task.py --check"
echo
