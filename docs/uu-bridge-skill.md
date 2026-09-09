---
name: uu-bridge-skill
description: "Drive a coding agent on a remote Mac via UU CLI + TCP bridge."
version: 2.0.2-sync-reliable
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
> v2.0.2-sync-reliable（2026-09-10）：主方案是**同步 TCP 桥 + UU 端口映射**；GUI 只负责一次性映射和必要的文件传输，日常任务不依赖 computer-use。

## When to use

- 用户在 Mac A，想让 Mac B 上的 pi / Claude Code / Codex 干活，且**日常操作要纯 CLI、可脚本化**
- 关键词：跨设备 agent 编排、远程 pi worker、remote agent orchestration、UU-bridge、端口映射、pi-bridge
- 已有 UU 远程主控/被控端登录同账号，Mac B 已装 pi

## 核心架构（v2.0.2，动手前必画）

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
| **A：TCP 桥 + 端口映射（唯一主流程）** | 默认 | `uu-task.py "任务"` | ❌ 日常不需要 |
| B：term + tmux relay（历史维护工具） | 主流程故障且需要人工抢修 | 按旧 runbook 手动操作 | ✅ 仅维护时 |

## 模式 A 部署流程（一次性交付）

### 1. Mac A 生成并校验部署包

```bash
cd ~/Desktop/Hermes/scripts/uu-pi-remote
python3 uu-flow.py prepare
```

没有通过本地测试和包内 `manifest.sha256` 校验的文件不得传到 Mac B。部署包是唯一交付物，不再逐段粘贴源码或依赖固定 PID。

`prepare` 一次完成源码快照、语法校验、离线测试、打包及包字节校验，默认预算 60 秒。
未变源码和运行环境且包 SHA-256 一致才复用本地测试；`--force` 强制重测。
传送成功 JSON 报告中的 `package`，远端先按 `package_sha256` 校验；下文固定文件名仅为示例，须换成实际包名。
报告留在 `dist/receipts/`。只改 Mac A 流程脚本/文档，不重新部署或重启 Mac B。

### 2. 远端 Mac B 预检、暂存和切换

优先通过 UU「文件传输」把 tar 包放到 Mac B 的 `/tmp/`，再在目标用户终端执行短命令：

```bash
mkdir -p /tmp/uu-pi-remote-2.0.2-sync-reliable
tar -xzf /tmp/uu-pi-remote-2.0.2-sync-reliable.tar.gz \
  -C /tmp/uu-pi-remote-2.0.2-sync-reliable
/tmp/uu-pi-remote-2.0.2-sync-reliable/install-remote.sh \
  /tmp/uu-pi-remote-2.0.2-sync-reliable
```

如果 UU 文件传输不可用，目标机可浅克隆已确认的私有仓库 commit，再由仓库中的
`build-package.sh` 生成同样的带 `manifest.sha256` 的部署包；先回读 commit 和包内
manifest，再运行安装器。GUI 连续两次无可验证进展或超过五分钟时停止重试，不再逐段粘贴源码或 base64。

安装器会按实际解析到的 Python、Node、pi 路径生成 LaunchAgent，先在临时端口启动暂存 bridge 并直接探测 `get_state`，再备份实际文件、原子替换、bootstrap/kickstart `gui/<uid>/com.uu.pi-bridge`，最后探测 7007。任何预检或切换失败都不得继续覆盖；切换失败会尝试从本次备份回滚。

当前 macOS LaunchAgent 模板不声明 `ProcessType=Background`，该配置随最终修订通过了现场验收；此前同时改变了多项因素，尚未单变量证明该字段就是故障根因。不要把交互式 shell 能运行 pi 当作 LaunchAgent 已验证，必须以 staged/live `get_state` 为准。

### 3. 主控端配置 UU 端口映射（一次 GUI）

UU 主界面 → 目标设备卡片 →「更多」→「端口映射」→「+ 添加」→
名称 `pi-bridge` / 本地端口 `7007` / 目标地址 `127.0.0.1` / 目标端口 `7007` → 保存并启用。

端口映射的 TCP `OPEN` 只证明连接层；日常启用前必须跑 `--check`。映射的持久性取决于 UU 是否保留到目标设备的有效连接，不能把“保存过一次”当作永久在线。

### 4. 验证 + 日常使用

```bash
python3 uu-flow.py accept       # 一次实时 smoke，默认总预算 30 秒
# 版本发布的三次模型验收才用 accept --full（合计 90 秒）
# 编排入口：
python3 uu-task.py "任务"
```

`--check` 只发 UUID 绑定的 `get_state`，不调用模型；普通任务在同一连接/同一 pi 会话中先检查就绪，再只发送一次 `prompt`。prompt 之后断线或超时不重发，退出码 5 表示“执行状态未知”。

日常任务不用额外先跑 `--check`，仅诊断时单独使用。`accept` 不复用历史健康结果，失败即停，
精确校验随机回复标记和 `agent_end`；`--full` 不替代重启、UU 重连和睡眠/唤醒专项测试。

环境变量：`UU_HOST`、`UU_PORT`、`UU_TIMEOUT`、`UU_CONNECT_TIMEOUT`、`UU_READY_TIMEOUT`、`UU_BRIDGE_EXPECTED_USER`、`UU_BRIDGE_RPC_CHECK_TIMEOUT`。`--json` 输出 request id、状态、阶段、耗时、最终事件和错误类别；stdout 保留最终回复，阶段信息写 stderr。

### 5. 已验证交付记录（2026-09-10）

- 版本：`2.0.2-sync-reliable`；GitHub `main` commit：`ed3b9eb384c9b8cf0e17064821f4042196a2ab84`。
- 目标 Mac B：`孙京君的MacBook Air`，用户 `sunjingjun`；服务 `gui/501/com.uu.pi-bridge`，监听 `127.0.0.1:7007`，live `pi-bridge.py` hash `4af8e98565a358b6f2094e5c903e87a099e98aaff5b616426acec54e45d4c5c9`。
- 回滚备份：`/Users/sunjingjun/.local/state/uu-bridge/backups/20260910-004628`。
- 本地 `17/17` 回归通过；暂存/live `get_state`、跨 UU `--check`、三次独立无副作用 smoke、bridge 重启后的 `--check` 均通过。睡眠/唤醒、关闭全部 UU 连接后的持久性和单独的受控 UU 重连专项仍未验证。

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

## 实测踩坑和故障边界（2026-09-08）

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

### 坑 5：远端部署大文件 → 只传完整包并做 hash 校验
- 传源码、长 heredoc、单行 base64 会被 UU 终端截断或破坏缩进。
- 正常流程使用一次性 tar 包、包内 `manifest.sha256` 和安装器预检。
- 不要把 7007 映射临时改成文件接收器：UU 可能先发空连接探测，导致 0 字节假上传；优先用 UU 文件传输并回读外层 tar 的 SHA-256，传输不可用时走已校验的 GitHub commit fallback。
- 文件传输 GUI 连续两次无可验证进展或超过五分钟时停止自动重试；在 hash/commit 校验前不得运行安装器。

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

### 坑 11：退出码和状态不能混为一谈
- 0 只表示本轮 agent 终止事件已收到且有最终 assistant 文本，不表示业务目标一定完成。
- 2 参数/本地配置错误；3 任务发送前连接或 RPC 就绪失败；4 远端明确拒绝、模型错误或需要交互；5 任务已发送后超时、断线或异常 EOF，状态未知。
- prompt ACK 只表示接收，不能作为任务完成；持续状态事件不能刷新总时限。

## 验收 checklist

### 模式 A（v2.0.2-sync-reliable）
- [ ] Mac A 本地 py_compile、bash -n、plutil、fake-pi 协议/生命周期测试通过
- [ ] 部署包完整，Mac B 回读 tar 包 SHA-256 与 Mac A 一致
- [ ] 安装器预检通过，目标 bridge 由 `gui/<uid>/com.uu.pi-bridge` 管理，不依赖固定 PID
- [ ] Mac B `lsof` 确认 `127.0.0.1:7007`，launchctl print 能读到服务
- [ ] 跨 UU `python3 uu-task.py --check` 成功匹配 request id
- [ ] 三次独立无副作用任务返回预期标记、退出码 0，且终端事件后 1 秒内退出
- [ ] bridge 重启和受控 UU 重连后再次 `--check`
- [ ] 明确记录端口映射/连接保留条件；睡眠唤醒未实测时标为未验证
- [ ] 错误信息能区分连接、bridge、pi、模型/交互四层

### 模式 B（CP6.1~6.4，2026-09-06 已通过）
- [ ] CP6.1 UU 通联 + 进 zsh + whoami + tmux + 断连重连
- [ ] CP6.2 get_state success + provider/model 正确
- [ ] CP6.3 bash 工具链 + worker 规则
- [ ] CP6.4 pi-computer-use GUI 链路
- [ ] CP6.5 重启恢复（独立 runbook）

## 复用代码入口

- `~/Desktop/Hermes/scripts/uu-pi-remote/`（本地工具包；入口 `uu-task.py`，部署用 `build-package.sh`/`install-remote.sh`）
- 仓库 `PMtfo/UU-bridge`（private）：pi-bridge.py / uu-task.py / com.uu.pi-bridge.plist / README.md / docs/

## Related skills

变更记录：2026-09-10 / Codex：将方案文档同步到 `2.0.2-sync-reliable`；记录动态用户/pi 路径、30 秒冷启动探针、GitHub commit fallback 和孙京君的 MacBook Air 现场验收结果。睡眠/唤醒与全断开持久性保持未验证，不把保存过映射推断为永久在线。

- `computer-use` — 本机桌面自动化（模式 B 兜底才用，模式 A 不需要）
- `macos-gui-automation` — cua-driver CLI 直调（端口映射一次性配置时用）
- `codex-mcp-bridge` — Codex ↔ Sun 飞书双向通知
- `coding-agent-sdks` — pi / Claude Code / Codex SDK 综述
