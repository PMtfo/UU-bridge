# UU-bridge 实战经验：从未实践过的部分

writer=pi；记录日期：2026-10-15（Asia/Shanghai）。

本文件补充 skill 与 operations.md 里**没有、也无法从理论推导**的现场结论。
全部来自一次完整的跨机建设：把 Mac mini（Sun-PH，`/Users/a1`）的整套 pi 能力
迁到 work的iMac（`/Users/work`），并切换生产。

结论按「与既有文档冲突」优先排列。凡与本文冲突的，以本文为准（因为本文有实测证据）。

---

## 一、最重要：UU 端口映射不是唯一路径，同内网应优先直连

### 1.1 既有文档的隐含假设

skill 与 operations.md 把「UU 端口映射」当作调用远端 pi 的唯一通道：
先在 UU 面板加映射（本机 `127.0.0.1:1700x` → 目标 `127.0.0.1:7007`），
再用 `uu-task.py --target <alias>` 调用。

**这在两台机器同处一个内网时是绕远路。**

### 1.2 实测结论

两台 Mac 直接可达（ping 延迟 ~10ms）。在目标机上把 bridge 暴露到局域网即可：

```python
# 目标机：fwd.py —— 把 0.0.0.0:17004 转发到 127.0.0.1:7007
LISTEN_HOST = "0.0.0.0"; LISTEN_PORT = 17004
TARGET_HOST = "127.0.0.1"; TARGET_PORT = 7007
# 纯标准库 TCP 转发，macOS 自带 python3 即可运行
```

发起机直接连目标 IP：

```python
sock = socket.create_connection(("<目标 IP>", 17004), timeout=10)
sock.sendall((json.dumps({"id": req_id, "type": "get_state"}) + "\n").encode())
# 同一连接内先 get_state 就绪检查，再发 prompt，等 agent_end
```

**实测 0.9 秒响应**，比 UU 映射路径更快，且省掉 GUI 配置步骤。

### 1.3 三条通道的取舍

| 通道 | 延迟 | 稳定性 | 依赖 | 适用 |
|---|---|---|---|---|
| **① 内网直连 RPC** | ~0.9s | 高 | 两机同内网 | **主力** |
| ② HTTP 代理（轮询队列） | ~1s | 中 | 需常驻代理进程 | 传文件、跑任意 shell |
| ③ UU 终端 GUI + OCR | ~10s | 低 | UU 终端会话 | 首次部署、救援 |

**① 优先**：能用就先用，不要默认走映射。
**② 的定位**：① 不可达时（跨网段、无内网互通），用「目标机轮询发起机 HTTP 队列」替代。
**③ 的定位**：只在 ①② 都不通时用（见第四节）。

### 1.4 直连的前提与风险

- **前提**：两机同内网可达（先 `ping` 验证，不要假设）。
- **风险**：直连路径**没有 UU 的身份校验**，任何能访问该端口的进程都能驱动远端 pi。
  仅限受信内网；跨网段/不可信网络必须回到 UU 映射。
- **端口选择**：用高位端口（如 17004），避开 7007（bridge 本体绑定 loopback）。

---

## 二、必须用「用户会话进程」启动 bridge，launchd 会失败

### 2.1 现象（极易误判）

用 launchd 加载 `com.uu.pi-bridge.plist` 后：

- plist 显示已加载，`lsof` 显示 7007 在监听
- **但每个 RPC 请求都超时**：`get_state` 无响应
- bridge 日志显示 `spawned ... out=0`，10 秒后 `stdout_drain_timeout`
- pi 的 stderr 日志**为空**（最误导人的一点）

### 2.2 根因

```
env: node: No such file or directory
```

launchd 启动的进程 **PATH 被重置**为 `/usr/bin:/bin:/usr/sbin:/sbin`，
plist 里 `EnvironmentVariables.PATH` 声明的路径**未生效**。

pi 的 shebang 是 `#!/usr/bin/env node`，`/usr/local/bin` 不在 PATH 里 → 找不到 node → pi 静默失败。

### 2.3 诊断方法（一行定位）

```bash
# 用 launchctl 启动一个探针，输出它实际看到的 PATH
launchctl submit -l com.test.pathprobe -- /bin/bash -c 'echo $PATH > /tmp/pathprobe.txt'
cat /tmp/pathprobe.txt
# 输出：/usr/bin:/bin:/usr/sbin:/sbin   ← plist 里的 PATH 不见了
```

### 2.4 修复：用用户会话进程 + 保活

```bash
# 正确：nohup 启动，父进程可以是 1
cd "$HOME"
PI_BIN="$HOME/.local/bin/pi" PI_BRIDGE_PORT=7007 \
  nohup /usr/bin/python3 "$HOME/pi-bridge.py" > /tmp/pi-bridge.log 2>&1 &
```

再用保活脚本定期检查（`uu-services.sh` / `imac-standalone-keepalive.sh`）：

```bash
while true; do
  lsof -nP -iTCP:7007 -sTCP:LISTEN >/dev/null 2>&1 || start_bridge
  lsof -nP -iTCP:17650 -sTCP:LISTEN >/dev/null 2>&1 || start_daemon
  sleep 30
done
```

### 2.5 补充：某些机器 launchctl 完全不可用

work的iMac 上连最小 plist 都无法加载：

```
$ launchctl bootstrap gui/501 /tmp/test.plist
Bootstrap failed: 5: Input/output error
```

换 `launchctl load` 同样报错。**判断标准**：最小 plist 也加载不了 = launchd 在该机会话下不可用，
必须走保活脚本方案，不要再尝试修 plist。

---

## 三、`~/Library` 遍历会阻塞并雪崩（TCC 保护）

### 3.1 现象

目标机上 pi 执行 `find /Users/work` 时**挂死 24 分钟**，进而：

- 该任务的 pi 会话无法收尾，运行记录永停 `running`
- 挂死的进程**持有目录句柄**，后续 `ls`/`find` 全部排队
- 新 find 继续堆积，**系统负载从 1.4 飙到 8.96**
- 两条控制通道（RPC / HTTP 代理）**同时超时**

### 3.2 根因

macOS TCC 保护：**未被授予「完全磁盘访问」的进程遍历 `~/Library` 会阻塞而非报错**。

归因链显示责任进程是 UU 远程客户端（`UURemote.app`）——因为命令继承它的会话上下文。
（本机侧通过 SSH 或终端直接执行不受影响。）

### 3.3 诊断

```bash
# 逐个顶层目录测试（带超时，避免自己挂死）
for d in ~/Documents ~/Library ~/.agents ~/.pi; do
  printf '%-24s ' "$d"
  perl -e 'alarm 5; exec @ARGV' find "$d" -maxdepth 3 -name '*.json' >/dev/null 2>&1 \
    && echo OK || echo "HANG(exit=$?)"
done
# 输出：~/Library  HANG(exit=142)
```

### 3.4 缓解

**不要指望「修好 TCC」**。实际做法是绕开：

```bash
#!/bin/bash
# safe-find.sh —— 只扫白名单目录，每目录独立超时
SAFE_DIRS=(
  "$HOME/Documents" "$HOME/.agents" "$HOME/.codex"
  "$HOME/.pi" "$HOME/plugins" "$HOME/agent-bootstrap"
)
for dir in "${SAFE_DIRS[@]}"; do
  perl -e "alarm 15; exec @ARGV" find "$dir" "$@" 2>/dev/null
done
```

**并在全局规则里加硬约束**：

```markdown
[rule:filesystem.bounded-scan] 禁止无界文件系统扫描。
- 禁止 `find ~`、`find /Users/xxx`、`find ~/Library`、`grep -r ~`、`du -sh ~`
- 查找必须限定在已知安全目录并加 `-maxdepth`
- 优先用 `bash ~/safe-find.sh`
- 发现挂死立即 `pkill -9 -f 'find /Users/xxx'`，再核对 `uptime`
```

### 3.5 清理挂死进程

```bash
pkill -9 -f 'find /Users/work'
sleep 2
uptime   # 确认负载回落
```

**注意**：清理后负载立即下降、通道立即恢复 —— 这是判断「是否真的是 find 雪崩」的验证点。

---

## 四、UU 终端 GUI 不能程序化读写（救援通道的现实边界）

### 4.1 输入：特殊字符会被改写

实测 `sw_vers -productVersion` 经 AX typeText 输入后变成 `swvers-em**V=`。
**结论：不要用 typeText 向 UU 终端发命令。**

**可靠路径**：

```bash
# 1) 命令放本机剪贴板（UU 会把本机剪贴板同步到远端）
printf '%s' "<命令>" | pbcopy
# 2) 聚焦终端窗口 → Cmd+V → Return
#    （走 UI 自动化，不要用键盘注入工具的 modifier 组合）
```

**长命令一律 base64**，避免任何引号/特殊字符问题：

```bash
B64=$(base64 -i script.sh | tr -d '\n')
printf 'echo %s | base64 -d > /tmp/x.sh && bash /tmp/x.sh' "$B64" | pbcopy
```

### 4.2 输出：读不到回显

UU 终端窗口是**视频流渲染**：

- AX 树里**没有终端文本**（只有窗口标题）
- 剪贴板**只单向同步**（本机→远端；远端 `pbcopy` 传不回来）
- 因此无法用常规方式读取命令输出

**可行的兜底**：截图 + OCR

```bash
# 用有屏幕录制权限的进程截图（能操作 App 的工具通常已获授权）
ocu call get_app_state --args '{"app":"UURemote"}' \
  | python3 -c "import json,sys,base64; d=json.load(sys.stdin); [open('/tmp/w.png','wb').write(base64.b64decode(c['data'])) for c in d['content'] if c.get('type')=='image']"

# Vision OCR（Swift 自建，长这样）
# swiftc -O ocrtool.swift -o ocrtool && ./ocrtool ocr /tmp/w.png
```

**OCR 通道的实际效率**：每条命令约 10 秒（截图 + OCR + 解析），且需人工核对。
**只用于首次部署/救援，不要作为日常通道。**

### 4.3 更好的做法：让远端主动回报

首次能粘贴一条命令后，**立刻建立一条主动回报通道**，之后就不用 OCR 了：

```bash
# 在远端跑一个轮询代理，主动从发起机取任务、执行、回传结果
while true; do
  TASK=$(curl -s -m 10 "$SERVER/next")
  [ -n "$TASK" ] && { ID=...; OUT=$(bash -c "$CMD" 2>&1); curl -X POST -d "{...}" "$SERVER/result"; }
  sleep 1
done
```

发起机侧只写文件即可下发任务（见 `uu-agent.sh` / `uu-agent-server.mjs`）。

**这是「UU 终端 + OCR」和「完整 RPC」之间的桥**：只需粘贴一次，后续全自动。

---

## 五、跨机迁移工程：路径改写

### 5.1 必须改写的范围（实测 94 文件 / 2444 处）

`/Users/<旧用户>` → `/Users/<新用户>`，**这些位置都要覆盖**：

| 位置 | 易漏 | 说明 |
|---|---|---|
| 项目脚本（`.sh`/`.mjs`/`.py`） | | 最常见 |
| **`~/.pi/agent/mcp.json`** | ⚠️ **极易漏** | MCP server 的 args/cwd 是硬编码路径 |
| **`~/.pi/agent/memory/`** | ⚠️ **极易漏** | MEMORY.md + daily + recovery |
| **`~/.pi/agent/sessions/`** | ⚠️ | 会话正文 + cwd 字段 |
| **`sessions/*/subagent-artifacts/`** | ⚠️ | 非 jsonl 格式，需单独处理 |
| `~/.codex/agents/*.toml` | | AI 角色定义 |
| `~/plugins/**/skills/**` | | skill 里的脚本与 SSOT 文档 |
| `~/.agents/skills/**` | | |

**实测漏掉的**：`mcp.json`（3 处）、`memory/`（2159 处）—— 前者导致 MCP 无法启动，后者导致记忆检索指向错误路径。

### 5.2 系统性检查脚本

改完后必须跑一次全量扫描，**不要相信「我记得改了」**：

```bash
#!/bin/bash
# check-paths.sh —— 逐目录统计残留
TARGETS=(~/.pi/agent ~/.agents ~/.codex ~/.claude ~/.config ~/plugins ~/agent-bootstrap ~/Documents/pi)
INCLUDE="--include=*.json --include=*.mjs --include=*.js --include=*.sh --include=*.md --include=*.py --include=*.toml --include=*.plist"
for d in "${TARGETS[@]}"; do
  [ -d "$d" ] || continue
  n=$(grep -rl $INCLUDE '/Users/旧用户' "$d" \
      --exclude-dir=node_modules --exclude-dir='.venv' --exclude-dir='.git' \
      --exclude-dir='__pycache__' --exclude='*.bak*' 2>/dev/null | wc -l)
  [ "$n" -gt 0 ] && echo "  $d: $n 个文件"
done
```

### 5.3 机械替换的副作用（必须人工复查）

简单 `sed s|/Users/a1|/Users/work|g` 会破坏**描述迁移本身的句子**：

```
原文：从 `/Users/a1` 迁移到 `/Users/work`
被改成：从 `/Users/work` 迁移到 `/Users/work`   ← 语义矛盾
```

**处理**：改写后 grep 出这类模式人工订正：

```bash
grep -rn 'from `/Users/work.*to `/Users/work\|/Users/work.*迁移到.*/Users/work' .
```

### 5.4 会话历史的迁移（要"无差别体验"时）

会话目录名**编码了 cwd 路径**，必须同步改名：

```python
# 目录改名
entry.replace("--Users-a1-", "--Users-work-")

# 内容改写（逐行解析 JSON 后递归替换，避免破坏结构）
for line in open(f):
    d = json.loads(line)
    nd, count = rewrite_obj(d)   # 递归改所有字符串
    out.append(json.dumps(nd, ensure_ascii=False))
```

**必须同步迁移**：

- `~/.pi/agent/sessions/`（会话本体）
- `~/.pi/agent/pi-web-session-index.json`（**会话索引，不改会导致界面列表对不上**）

**验证方法**：逐目录对比两机的会话数，必须完全一致。

---

## 六、应用依赖要重建，不要直接复制

跨机复制以下内容会失败（含绝对路径或绑定设备）：

| 内容 | 为什么不能复制 | 正确做法 |
|---|---|---|
| Python venv | `bin/python` 是**绝对符号链接**指向旧机 | 用同版本 Python 重建 venv |
| ollama 自定义模型 | 名字是自定义的，无法 `ollama pull` | 传 `blobs/` + `manifests/` |
| HF 模型缓存 | 结构含软链，需保证可达 | 传整个 `hub/`，验证断链为 0 |
| Chrome 登录态 | 绑定设备指纹 | 在新机重新登录 |
| npm 全局包 | 需重新解析依赖 | `npm install --global --prefix ~/.local` |
| pi 的 `@earendil-works/*` | 与 App 内置版本不匹配会报 API 错 | **软链到 App bundle 内**，不要 npm 装 |

**`@earendil-works/*` 的坑特别值得记**：

```
Error: (0, _piAi.toToolDeclaration) is not a function
```

原因：npm 装的 `pi-subagents` 配套包与 `Pi Agent.app` 内置的 pi 运行时 API 不兼容。
修法（target 必须是软链，src 是 App 内的包）：

```python
APP = '/Applications/Pi Agent.app/Contents/Resources/resources/server/node_modules/@earendil-works'
DST = os.path.expanduser('~/.pi/agent/npm/node_modules/@earendil-works')
for n in ['pi-agent-core','pi-ai','pi-coding-agent','pi-tui']:
    os.symlink(os.path.join(APP, n), os.path.join(DST, n))
```

---

## 七、首次部署的最小路径（实测）

把上面的结论合成一条最短路径：

```
1. 发起机确认可达性
   ping <目标 IP>            # 不通则回退 UU 映射方案

2. 目标机开被控（UU 远程 → 允许被控 + 远程终端）
   发起机：uuyc-cli device list 确认目标在线

3. 建立救援通道（UU 终端）
   uuyc-cli term <device-id>   # 打开终端窗口
   首次可能提示"被控端已锁屏" —— 需在目标机解锁一次

4. 用剪贴板粘贴一条 bootstrap 命令（base64 长命令）
   该命令启动轮询代理，主动回连发起机

5. 之后全部走代理通道（HTTP 队列），不再需要 OCR

6. 部署 bridge（用户会话进程，不是 launchd）
   验证：本机直连目标 17004，get_state 成功

7. 用直连 RPC 做正式验收（0.9 秒响应为正常）
```

**关键判断点**：

- 第 3 步若提示锁屏 → **必须让用户在目标机解锁**，不要尝试绕过
- 第 6 步若 launchd 报 error 5 → **放弃 plist，直接用保活脚本**
- 第 7 步若无响应 → 查 `ps eww` 看实际 PATH（见第二节）

---

## 八、与既有文档的差异汇总

| 既有文档 | 本文修正 |
|---|---|
| 隐含「UU 映射是唯一通道」 | 同内网应优先直连（0.9s vs 数秒） |
| 安装器用 launchd | launchd 会因 PATH 重置导致 pi 静默失败；某些机器 launchctl 完全不可用 |
| 未提 `~/Library` 阻塞 | TCC 阻塞会导致雪崩，必须禁止无界 find |
| 未提 UU 终端读写限制 | 输入用剪贴板、输出靠 OCR/代理回报 |
| 未提迁移工程 | 路径改写范围、易漏点、副作用、会话迁移方法 |
| 未提依赖重建 | venv/模型/登录态/`@earendil-works` 的处理 |

**替代关系**：本文不推翻原有流程，而是补充「原流程跑不通时怎么办」。
原文档的 UU 映射路径在其适用场景（跨网段、需要 UU 身份校验）下仍然正确。
