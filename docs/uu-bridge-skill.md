---
name: uu-bridge-skill
description: "Drive a coding agent on a remote Mac via UU CLI + TCP bridge."
version: 2.0.0
author: Hermes Agent
license: MIT
platforms: [macos]
metadata:
  hermes:
    tags: [remote-agent, rpc, pi, claude-code, codex, uuyc-cli, tmux, cross-mac, uu-bridge, port-forward, pi-bridge]
    category: devops
    related_skills: [computer-use, codex-mcp-bridge, coding-agent-sdks, macos-gui-automation]
---

# UU-bridge — 跨 Mac 驱动远端 coding agent（UU 远程 + TCP 桥）

> 完整方案仓库：`PMtfo/UU-bridge`（private）。
> v2.0（2026-09-07）重大升级：**主方案改为「TCP 桥 + UU 端口映射」纯 CLI**，告别 computer-use / GUI relay。

## When to use

- 用户在 Mac A，想让 Mac B 上的 pi / Claude Code / Codex 干活，且**日常操作要纯 CLI、可脚本化**
- 关键词：跨设备 agent 编排、远程 pi worker、remote agent orchestration、UU-bridge、端口映射、pi-bridge
- 已有 UU 远程主控/被控端登录同账号，Mac B 已装 pi

## 核心架构（v2.0，动手前必画）

```
主控端 Mac A                    远端 Mac B
┌──────────────────┐            ┌──────────────────────┐
│ uu-task.py (CLI) │            │ pi-bridge.py (常驻)  │
│  发 JSONL         │  UU 端口映射 │  TCP 127.0.0.1:7007  │
│  nc 127.0.0.1:7007├───────────▶│   ↓ 每连接 spawn     │
│  读回 agent_end   │  (TCP 隧道)  │  pi --mode rpc       │
└──────────────────┘            └──────────────────────┘
```

**核心洞察（必记）**：pi 的 RPC 是 **stdin/stdout 协议（JSONL），不监听 TCP**。
所以不能直接端口映射 pi。解法：远端跑 `pi-bridge.py` 把 TCP 桥接到 `pi --mode rpc` 的
stdio，再用 UU「端口映射」把桥端口映射到本地。之后主控端纯 CLI。

## 两种模式

| 模式 | 触发条件 | 日常操作 | 需要 computer-use |
|---|---|---|---|
| **A：TCP 桥 + 端口映射（首选）** | 默认 | `uu-task.py "任务"` | ❌ 仅一次性配置端口映射 |
| B：term + tmux relay（兜底） | 端口映射不可用/未配置 | GUI 弹窗手动 tmux | ✅ 每次 |

## 模式 A 部署流程（一次性）

### 1. 远端 Mac B 部署 pi-bridge.py

```bash
# 传 pi-bridge.py 到 Mac B（见"远端文件传输"踩坑）
python3 -m py_compile /Users/a1/pi-bridge.py   # 语法检查
nohup python3 /Users/a1/pi-bridge.py > /tmp/pi-bridge.log 2>&1 &
lsof -iTCP:7007 -sTCP:LISTEN -n -P   # 期望 127.0.0.1:7007 (LISTEN)
# 生产：cp com.uu.pi-bridge.plist ~/Library/LaunchAgents/ && launchctl load ...
```

### 2. 主控端配置 UU 端口映射（唯一一次 GUI）

UU 主界面 → 目标设备卡片 →「更多」→「端口映射」→「+ 添加」→
名称 `pi-bridge` / 本地端口 `7007` / 目标地址 `127.0.0.1` / 目标端口 `7007` → 保存。

### 3. 验证 + 日常使用

```bash
nc -z 127.0.0.1 7007 && echo OPEN
python3 uu-task.py "查一下今天北京天气，用中文回答"
```

## 模式 B 兜底（term + tmux relay，旧方案）

### 远端常驻

```bash
tmux new-session -d -s pi-rpc -x 220 -y 50 \
  'pi --mode rpc --no-session 2>&1 | tee -a ~/pi-rpc.log'
```

### 手动 relay 黄金命令（用户在 UU GUI 弹窗 a1 zsh 里跑）

```bash
# ⚠️ 必须两条分开：-l 发 JSON，再单独 Enter。合并成一条会把 Enter 当字面文本
tmux send-keys -t pi-rpc -l '{"id":"cp62-1","type":"get_state"}'
tmux send-keys -t pi-rpc Enter
# 读响应——⚠️ 必须 -S 回看
tmux capture-pane -t pi-rpc -p -S -200 | grep cp62-1
```

## 实测踩坑（2026-09-07 补充，重要）

### 坑 1：pi RPC 不监听 TCP（模式 A 的根因）
pi `--mode rpc` 是 stdio 协议，`--rpc` 不开放端口。**必须先 pi-bridge.py 桥接**，端口映射才有东西可映射。

### 坑 2：uuyc-cli Mac 语法 ≠ 官方博客
- Mac 用 `term <deviceId>`，无 `--device-id`/`--shell`（Windows 文档遗物）
- 本机路径 `/Applications/UURemote.app/Contents/Helpers/uuyc-cli`

### 坑 3：uuyc-cli 无端口映射子命令
`uuyc-cli` help 里只有 version/status/user/device/cloudpc/assist/term/echo。端口映射是**纯 GUI 功能**，只能 GUI 配一次。

### 坑 4：端口映射「保存后立即启用」按钮 AX 不可见 + 合成点击无效（本 skill 实测）
- AX 树里该按钮完全不存在（UU Electron 自绘 checkbox 按钮），`set_value` 能填字段但找不到按钮
- cua-driver 合成鼠标点击（foreground/background/scope=desktop）均 `effect: unverifiable`，光标移到按钮上但按钮无响应
- **结论：端口映射保存这步让用户手动点**，别为它写 computer-use 自动化——一次性操作，投入产出比极低

### 坑 5：远端部署大文件 → 用 heredoc 按行分段
- 超长单行 base64（>1KB）会被 UU 远程终端截断 → `base64: invalid`
- 按**字符数**切分 heredoc 会在单词中间断开（`subprocess.DEVNULL` 拆成 `subproc`+`ess.DEVNULL`）→ SyntaxError
- **正解：按行切分，每段 <600 字符，边界在换行处**，`cat >> file << 'PYEOF'` 追加

### 坑 6：cua-driver type_text 标点转全角
`"` `{` `:` `(` 会被输入法转全角 → JSON/SQL 解析失败。**用 clipboard_write + Cmd+V 粘贴**（字节级保真）。

### 坑 7：剪贴板并发覆盖
粘贴前 `pbpaste` 验证内容；粘完立刻动作。

### 坑 8：press_key 偶发 delivery_failed
窗口失焦/被遮挡报 `did not become focused` → bring_to_front(带 window_id) 恢复后重试；background 遇 minimized 窗口直接 refused。

### 坑 9：tmux send-keys -l 吞 Enter
`send-keys -t pi-rpc -l '{json}' Enter` 合并 → Enter 被当字面文本 → pi parse 失败。
**必须两条分开**。

### 坑 10：端口映射持久性
官方 FAQ：关闭端口映射面板后映射"不会继续"，连接保留取决于是否还有远控视频/文件传输连接在跑。所以日常要保一个 UU 连接在线。

## 验收 checklist

### 模式 A（v2.0 新增）
- [ ] 远端 pi-bridge.py 语法检查通过 + 监听 7007
- [ ] UU 端口映射已保存 + 本地 `nc -z 127.0.0.1 7007` OPEN
- [ ] `uu-task.py "任务"` 发任务读回 agent_end

### 模式 B（CP6.1~6.4，2026-09-06 已通过）
- [ ] CP6.1 UU 通联 + 进 zsh + whoami + tmux + 断连重连
- [ ] CP6.2 get_state success + provider/model 正确
- [ ] CP6.3 bash 工具链 + worker 规则
- [ ] CP6.4 pi-computer-use GUI 链路
- [ ] CP6.5 重启恢复（独立 runbook）

## 复用代码入口

- `~/Desktop/Hermes/scripts/uu-pi-remote/`（本地工具包）
- 仓库 `PMtfo/UU-bridge`（private）：pi-bridge.py / uu-task.py / com.uu.pi-bridge.plist / README.md / docs/

## Related skills

- `computer-use` — 本机桌面自动化（模式 B 兜底才用，模式 A 不需要）
- `macos-gui-automation` — cua-driver CLI 直调（端口映射一次性配置时用）
- `codex-mcp-bridge` — Codex ↔ Sun 飞书双向通知
- `coding-agent-sdks` — pi / Claude Code / Codex SDK 综述
