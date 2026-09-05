---
name: uu-bridge-skill
description: "Drive a coding agent on a remote Mac via UU CLI + tmux."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [macos]
metadata:
  hermes:
    tags: [remote-agent, rpc, pi, claude-code, codex, uuyc-cli, tmux, cross-mac, uu-bridge]
    category: devops
    related_skills: [computer-use, codex-mcp-bridge, coding-agent-sdks]
---

# UU-bridge — 跨 Mac 驱动远端 coding agent（UU 远程 + pi RPC）

> 本 skill 原名 `remote-worker-agent`（2026-09-06 更名）。完整方案仓库：`PMtfo/UU-bridge`（private）。
> 通过 UU 远程 CLI + tmux relay，让 Hermes 在自己 Mac 上驱动远端 Mac 上的 pi / Claude Code / Codex 干活。

## When to use

- 用户在 Mac A，想让 Mac B 上的 pi / Claude Code / Codex 干活
- 已有 UU 远程 macOS 主控端（4.7.0+）和被控端登录同账号
- 关键词：跨设备 GUI 自动化、批量远程运维、"远程 pi worker"、"remote agent orchestration"、"UU-bridge"

## ✅ 2026-09-06 实测结论（CP6.1~6.4 全部通过）

**链路可行性：can。** 京君通过 UU 远程 GUI 弹窗的终端（a1 zsh）+ tmux send-keys 驱动远端 pi RPC，实测打通：

| CP | 结果 | 关键证据 |
|---|---|---|
| 6.1 UU 通联 | ✅ | `uuyc-cli echo` hello / `device list` 见 lizhaohui 的 Mac / GUI 终端进 a1 zsh / whoami=a1 / **断开重连后 session 仍存活** |
| 6.2 RPC 通道 | ✅ | `get_state` success:true，provider=zhenguanyu-openai，model=openai-gpt-5.6-sol，sessionId 稳定 |
| 6.3 模型+工具 | ✅ | bash 执行 `echo PI_SMOKE_OK_CP63` 回传标记；完整事件链 agent_start→tool_execution→agent_settled；worker 规则（目标/步骤/结果/下一步）生效；0 成本 |
| 6.4 GUI 链路 | ✅ | pi-computer-use 枚举 6 窗口 / 前台识别 / 截图 127KB / Finder 聚焦（lsappinfo 验证）；helper accessibility+screenRecording 双 true |
| 6.5 重启恢复 | 🚫 按京君要求跳过（重启后不确定能连上） |

**关键架构属性（已验证）**：UU 远程终端只是"显示通道"；pi-rpc tmux session 活在被控端、由 launchd 保活（helper parentPid=1）。UU 断连/重连**不影响远端 agent 状态**。

## 实测踩坑（2026-09-06，重要）

### 坑 1：uuyc-cli Mac 版语法与官方博客不同
- 官方博客（Windows 视角）：`uuyc-cli term --device-id <id> --shell zsh`
- **Mac 实测**：`uuyc-cli term <deviceId>` 或 `term open <id>`；`--m <name>` 按名模糊匹配；**无 `--shell` 参数**（shell 由被控端决定）
- 本机路径：`/Applications/UURemote.app/Contents/Helpers/uuyc-cli`（不是 Win 的 `.../bin/uuyc-cli.exe`）

### 坑 2：uuyc-cli term 不是持久进程
- `term` 输出 "正在打开终端..." 后**立即退出**（exit 0），真正 zsh 在 **UU 主 GUI 内部**渲染
- 所以：不能 background 起来驱动；**必须走 UU GUI 弹窗的终端窗口**（用户手动进）

### 坑 3：Hermes terminal 子进程调 osascript 无 TCC 授权
- Hermes desktop 授权了辅助功能 ≠ 它的 venv python→bash→osascript 子进程有授权
- osascript 是独立签名二进制（com.apple.osascript），系统设置里**加不进 /usr/bin/osascript**（Finder 搜不到系统目录）
- **结论：别走 osascript 驱动 GUI 这条路。** 正确路径是用户在 UU GUI 终端窗口手动操作

### 坑 4：tmux capture-pane 默认"看起来空"
- pi 响应可能在历史里，`capture-pane` 不带 `-S` 只显示可见区
- **必须 `tmux capture-pane -t pi-rpc -p -S -200`**（回看 200 行）才能抓到
- 发命令后等几秒再 capture（模型 thinking=high 有延迟）

### 坑 5：模型自主降级（正面发现）
- CP6.4 中 act_ui keypress 参数 schema 校验失败，模型**自主切换**到 osascript Finder reopen + lsappinfo 验证，成功兜底
- zhenguanyu 的 openai-gpt-5.6-sol 在远端 agent 有真实 fallback 能力，不会假成功

## 核心架构（动手前必画）

```
┌─────────────────────────┐
│ Mac A (Hermes 主控)      │
│  Hermes / User prompt    │
│        ↓                 │
│  tmux: hermes-ctl (可选) │
│        ↓                 │
│  UU term (PTY or GUI)    │
└────────────┬─────────────┘
             │  UU 远程中继 (网易)
             ↓
┌─────────────────────────┐
│ Mac B (远端 worker)      │
│  zsh (auto-unlock ON)    │
│        ↓                 │
│  tmux: pi-rpc (常驻)     │
│        ↓                 │
│  pi --mode rpc --no-session │
└─────────────────────────┘
```

**红线**：Hermes 这台**不要**自己开 socket / SSH 隧道绕开 UU。所有流量走 `uuyc-cli term` 或 `device connect` 单一通道，链路可审计。

## Mac 主控端 UU CLI 真实语法（与官方博客不一致——必踩）

官方博客（uuyc.163.com/blog/20260625-cli.html）写的语法：

```
uuyc-cli term --device-id <id> --shell zsh    # ❌ Mac 上不存在
```

**macOS 主控端实测正确**（Hermes Mac 26.5.1, UURemote 4.38.0）：

| 用途 | 命令 |
|---|---|
| 测联通 | `uuyc-cli echo` → 返回 `hello` |
| 列设备 | `uuyc-cli device list` → JSON |
| 弹 GUI 远控 | `uuyc-cli device connect <deviceId>` 或 `device connect --m "name"` |
| 进 zsh | `uuyc-cli term <deviceId>` / `term open <deviceId>` / `term --m "name"` |
| 关 zsh | `uuyc-cli term exit <deviceId>` / `term exit <id> --clear` |
| 查状态 | `uuyc-cli device status` → `hasActiveConnections` |
| 验版本 | `uuyc-cli version` |

**关键差异**：
- `--device-id` / `--shell` 是 **Windows** 文档遗物，**Mac 不接受**
- shell 类型由**被控端**决定，不由 CLI 指定
- `term` 不是持久进程——它下发命令给主 GUI 应用，由 GUI 用 XPC + 辅助访问驱动对端 shell

## 权限不对称（Hermes 这台必踩的坑）

`uuyc-cli term` 和 `device connect` 在 Hermes Mac 上行为**不对称**：

| 命令 | 行为 | 需要权限 |
|---|---|---|
| `device connect <id>` | 弹 GUI 远控窗口，可用 | ❌ 不需要辅助功能 |
| `term <id>` | **进程秒退**，连接未建立 | ✅ **必须** UURemote.app + 网易UU远程 拿辅助功能 + 屏幕录制 |

Hermes 这台没授权辅助功能时（系统设置 → 隐私与安全性）：
- ❌ `term` 进程立即退出
- ❌ `device status` 仍可能显示 `isConnecting: true`（误导）
- ✅ `device connect` 弹 GUI 窗口可用——但 GUI 在 UU Electron 内部渲染，**osascript / expect 都驱动不了**

**fallback 路径**：GUI 弹窗 + 用户手动在弹出的 zsh 里跑命令，agent 读 GUI 截图判断结果。

### TCC 架构真相：哪个进程需要授权？

macOS TCC 是按**实际发起请求的进程签名**授权的。Hermes 这台跑 AppleScript 链路：

```
Hermes desktop app / Terminal.app / iTerm2
  └─ shell (bash / zsh)
       └─ Python / Node 子进程
            └─ osascript  ← 必须是这个进程在 TCC 列表里
                 └─ 驱动 System Events / GUI 窗口
```

**关键错误认知**：用户给"终端"或"Hermes"授权 ≠ osascript 自动有权限。`osascript` 是独立 Apple 系统二进制（路径 `/usr/bin/osascript`，签名 Identifier `com.apple.osascript`，**无 Team ID**），必须在 TCC 三个面板（辅助功能 / 屏幕录制 / 录屏与系统录音）里**单独加它**。

### 在系统设置里要加的真实名字（实测）

Hermes 这台 macOS 26.5.1 实测需要授权的进程：

| TCC 面板 | 加什么 | 真实文件路径 / 标识 |
|---|---|---|
| 辅助功能 | `osascript` | `/usr/bin/osascript` |
| 辅助功能 | `网易 UU 远程` 或 `UURemote.app` | `/Applications/UURemote.app` |
| 辅助功能 | `终端` / `iTerm` / `Hermes` | 已在列表的可保留 |
| 屏幕录制 | 同上三个 | 同上 |
| 录屏与系统录音 | 同上三个 | 同上 |

**加 `/usr/bin/osascript` 的两种方法**（按优先级）：

1. **触发自动授权**（推荐）：用户开 Terminal.app 跑 `osascript -e 'tell application "System Events" to get name of every process'` —— macOS 弹首次运行授权窗，自动把 Terminal.app 加进 TCC。Hermes 路径下若 Terminal.app 已授权，`osascript` 子进程仍需自己授权。
2. **手动加**：系统设置 → 隐私与安全性 → 辅助功能 → 点 `+` → 顶部菜单"前往"→"前往文件夹" → 输 `/usr/bin/osascript` → 选中打开 → 开开关。`osascript` 是 Apple 系统组件，**没有 Developer ID 签名**，某些 macOS 版本下 `+` 按钮找不到它——遇到这种情况回退到方法 1。

加完后必须：

```bash
pkill -f osascript   # 让 TCC 缓存刷新
```

### TCC 状态 smoke test 速查

```bash
# 已授权：返回完整进程列表（loginwindow, Finder, ... UURemote, Hermes, ...）
osascript -e 'tell application "System Events" to get name of every process'

# 已授权：返回窗口名
osascript -e 'tell application "System Events" to get name of every window of process "UURemote"'

# 未授权：错误码 -25211（无权限查询进程列表）或 -1728（无权限查窗口）
```

**Hermes 这台跑 `terminal` 工具的实际进程链**（调研结果，方便诊断 TCC 授权对象）：
- 我用的 bash 父进程：`/Users/sunjingjun/.hermes/hermes-agent/venv/bin/python`
- Python 父进程：`/Applications/Hermes.app/Contents/MacOS/Hermes`
- 所以 TCC 列表里看到 "Hermes" 是 Hermes desktop app 进程本身

## pi 远端常驻模式（Mac B 标准做法）

```bash
# tmux 常驻 session（launchd 兜底重启）
tmux new-session -d -s pi-rpc -x 220 -y 50 \
  'pi --mode rpc --no-session 2>&1 | tee -a ~/pi-rpc.log'

# 验证
tmux has-session -t pi-rpc && echo OK
tmux ls

# NDJSON 探活
tmux send-keys -t pi-rpc -l '{"id":"probe-1","type":"get_state"}'
tmux send-keys -t pi-rpc Enter
tmux capture-pane -t pi-rpc -p -S -200
# 期望：{"id":"probe-1","type":"response","success":true,"provider":"...","model":"..."}
```

**关键设计点**：
- `--no-session`：每次启动干净，无历史干扰
- `tee -a ~/pi-rpc.log`：stdout 既回 tmux pane 又落盘（pane 可视 + 落盘可追溯）
- session 名固定 `pi-rpc`：launchd plist / 测试脚本按此 attach
- `KeepAlive=false`（launchd）：人为 kill 后不自动重启，避免僵尸进程风暴

## Mac A 这边的 RPC client（核心产物）

**架构真相**：Hermes 这台的 tmux **不能**直接驱动 Mac B 的 tmux session——`tmux send-keys` 默认只对**本机 tmux server** 起作用。要跨机驱动，必须经 GUI 或 SSH 中转。

三种方案：

### 方案 A：纯 GUI 中转（无辅助访问权限时）
```
Hermes  →  用户手在 GUI 弹窗里复制粘贴 NDJSON
        →  a1 zsh  →  tmux send-keys  →  pi stdin
```

### 方案 B：辅助访问授权后的纯 CLI
```
Hermes  →  uuyc-cli term (PTY)  →  a1 zsh (远端)
                                →  attach pi-rpc
                                →  tmux send-keys  →  pi
```

### 方案 C：跨机 RPC（当前生产方案）
**A + 用户手动 relay**：Hermes 生成 NDJSON，用户在 GUI 弹出的 zsh 里粘贴。批量场景提前写好 fixtures。

**CP6.2 手动 relay 的黄金命令**（用户在 GUI 弹窗的 a1 zsh 里跑，逐条贴输出）：
```bash
# 往 pi-rpc 发一条 get_state（-l 防特殊字符被解释，再补 Enter）
tmux send-keys -t pi-rpc -l '{"id":"cp62-1","type":"get_state"}'
tmux send-keys -t pi-rpc Enter

# 读 pi 的响应——⚠️ 必须带 -S 回看，否则大概率"啥也没有"（响应常落在可见区之外，实测两次空输出）
tmux capture-pane -t pi-rpc -p -S -200 | tail -30
# 指定请求 ID 精确捞：tmux capture-pane -t pi-rpc -p -S -200 | grep 'cp62-1' | tail -3
# 响应是 NDJSON 流，agent 一次 prompt 会产生几十行事件（agent_start→tool_execution→agent_settled），
# 只看 tail -30 可能只看到中间；要拿最终汇报用 grep agent_settled 或 tail -80
```
只读 bash smoke / GUI smoke 同构：把 `{"type":"prompt","message":"..."}` 换成目标 NDJSON 即可。

## UU 远程被控端的必备配置（Mac B）

| 项目 | 操作 | 为什么 |
|---|---|---|
| UU 远程 4.7.0+ | 装最新版 | 旧版 Mac 被控端无终端能力 |
| 同一网易账号 | 登录 | 设备列表共享 |
| "允许本设备被控" | 勾选 | 让主控端能连 |
| 辅助功能 + 屏幕录制 | 授权 UU 远程 | 同主控端，缺一不可 |
| **自动解锁被控端** | **勾选** | 不勾每次进 term 都要手输系统密码 |
| 防休眠 | `sudo pmset -a disablesleep 1` | 远程连进来要 Mac 醒着 |
| 合盖不休眠（笔记本） | `sudo pmset -a displaysleep 0` | 笔记本可选 |

## NDJSON 协议（pi 的 RPC）

```jsonc
// 请求
{"id":"<unique>","type":"get_state"}
{"id":"<unique>","type":"get_commands"}
{"id":"<unique>","type":"prompt","message":"..."}
{"id":"<unique>","type":"abort"}

// 响应（success=true）
{"id":"<unique>","type":"response","success":true,"provider":"...","model":"...","sessionFile":null}

// 流式事件（agent_end 携带最终回复）
{"id":"<unique>","type":"agent_end","message":"..."}
{"id":"<unique>","type":"tool_execution_start","tool":"bash","args":{...}}
{"id":"<unique>","type":"tool_execution_end","result":{...}}
```

`--name <name>` / `-n <name>` 可设初始 session name；运行时通过 `set_session_name` 改。

## 验收 / checkpoint 模板

跨机 worker 第一次上线的标准 checkpoint（**不含重启——重启单独走 runbook**）：

| CP | 验证 |
|---|---|
| 6.1 | UU 远程通联 + 进 zsh + whoami 正确 + tmux ls 有 pi-rpc + 断连重连后 session 仍在 |
| 6.2 | `get_state` success=true，provider/model/sessionFile 与期望一致 |
| 6.3 | bash 工具调用成功，worker system prompt 结构（目标/步骤/结果/下一步）生效 |
| 6.4 | pi-computer-use GUI 链路通：列窗口 / 截图 / AX 树 / 低风险动作；UU 连接不中断 |
| 6.5 | **重启恢复——独立 runbook**，避免误触发 |

**断连重连恢复验证（实测命令，2026-09）**：UU 终端关闭再重登后，远端 agent 状态应完全不受影响（tmux 由 launchd 保活、独立于 UU 通道）——这是整套方案的可靠性底座，重连后跑这三条：

```bash
# 1. 身份 + session 存活
whoami && tmux has-session -t pi-rpc && echo "SESSION_ALIVE"
# 2. 重发 get_state（新 id）
tmux send-keys -t pi-rpc '{"id":"cp62-reconnect-1","type":"get_state"}' Enter
# 3. 捞响应
tmux capture-pane -t pi-rpc -p -S -200 | grep "cp62-reconnect-1" | tail -3
```

## Pitfalls (踩过的坑)

1. **不要 sudo 装 npm 全局包**——macOS 26 SIP 保护；用 nvm + `npm install -g --ignore-scripts` 或 `pnpm add -g`。
2. **pi-computer-use helper 在 `~/Applications/pi-computer-use.app`**——per-user 安装路径，**不是** `/Applications/`。系统设置里两个位置都看。
3. **每个 pi-computer-use prompt 都先列 helper 是否启动**——升级后 TCC 授权可能失效，需用户重新授权。
4. **tmux session 名固定 `pi-rpc`**——脚本按名字 attach，改名 = 链路断。
5. **provider 不要写进 auth.json**——auth.json 只存 key，provider 在 models.json。
6. **API key 不发到聊天 / memory / git commit**——只在 Mac B 的 auth.json 里，权限 `chmod 600`。
7. **单 tmux pane 多写入者会 request/response 混淆**——一次只能有一个 RPC client 写，要么串行要么用消息队列。Hermes 单人使用够用，**多人协作必须加锁**。
8. **`uuyc-cli device disconnect` 不带 ID 会断所有**——批量操作前明确目标。
9. **provider 在 `~/.pi/agent/models.json` 自定义 OpenAI 兼容网关**——**不是**官方 OpenAI；常用 zhenguanyu-openai + openai-gpt-5.6-sol。
10. **GUI 截图失败 ≠ GUI 链路断**——CP6.4 实测 `screencapture -l <winID>` 报 "could not create image from window"，但模型**自主降级**为按窗口边界截图 + `osascript Finder reopen` + `lsappinfo` 验证前台，成功兜底。判读验收结果时看最终 `agent_settled` 汇报，不要因中间某次 tool 报错就判 fail。
11. **CP6.1~6.4 已实测全部通过（2026-09）**——lizhaohui 的 Mac mini（a1，macOS 26.6.1 arm64）+ zhenguanyu 网关 + openai-gpt-5.6-sol + pi-computer-use helper（launchd 拉起，pid parentPid=1）。**链路可靠性已验证**：UU 只是显示通道，tmux+launchd 保活独立于 UU，断连重连不影响远端 agent 状态。

## 复用代码入口（已落盘）

`~/Desktop/Hermes/scripts/uu-pi-remote/`：
- `find-uuyc-cli.sh` — 定位 uuyc-cli 真实路径（Mac 包结构有 3 种变体）
- `connect.sh` — 一行连接（patch 过语法差异）
- `rpc-send.sh` — bash 版 RPC client（依赖本机 tmux，跨机靠 GUI 中转）
- `rpc-client.py` — Python 版（含自动 ID / 超时 / 并发安全）
- `checkpoint-6.sh` — CP6.1~6.4 一键验收（不含 6.5 重启）
- `post-auth-check.sh` — 授权完 UU 辅助功能后第一次验证
- `fixtures/` — NDJSON 模板
- `README.md` — 链路图 + 快速开始

完整方案仓库：`PMtfo/UU-bridge`（private, GitHub）。下次同类任务直接 `cd ~/Desktop/Hermes/scripts/uu-pi-remote/` 或 clone `PMtfo/UU-bridge`，不要从零写。

## Related skills

- `computer-use` — 本机桌面自动化（Cua driver），不是远端
- `codex-mcp-bridge` — Codex ↔ Sun 飞书双向通知
- `coding-agent-sdks` — pi / Claude Code / Codex SDK 综述（远端场景下读 pi 的 RPC 章节）
- `systematic-debugging` — UU 通道不通时按 4-phase 排查