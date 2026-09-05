# UU-bridge — 用网易 UU 远程 CLI 桥接驱动远端 Mac 上的 coding agent（pi / Claude Code / Codex）

> 京君（Sun Jingjun）个人远程 Agent 桥接方案 · 私有仓库
> 2026-09-06 实测：CP6.1~6.4 全部通过（lizhaohui 的 Mac mini / a1 / zhenguanyu 网关 / openai-gpt-5.6-sol）

## 这是什么

让你（Mac A / 主控端）通过 **网易 UU 远程 CLI（uuyc-cli）** 连到另一台 Mac（Mac B / 被控端），
驱动 Mac B 上常驻的 **pi coding agent（RPC 模式）** 干活——包括命令行、文件操作、甚至 GUI 桌面自动化（pi-computer-use）。

```
┌─────────────────────────┐
│ Mac A (主控, 这台)       │
│  Hermes / 用户          │
│        ↓                │
│  uuyc-cli term / connect│
└───────────┬─────────────┘
            │ 网易 UU 中继
            ↓
┌─────────────────────────┐
│ Mac B (被控, 远端)       │
│  zsh (a1)               │
│   ↓                     │
│  tmux: pi-rpc (launchd 保活)│
│   ↓                     │
│  pi --mode rpc          │
│   ├─ bash / 文件工具      │
│   └─ pi-computer-use (GUI)│
└─────────────────────────┘
```

## 为什么用 UU 远程而不是 SSH

| 对比项 | UU 远程 | 直接 SSH |
|---|---|---|
| 被控端需要公网 IP / 端口映射 | ❌ 不需要（网易中转） | ✅ 需要（或内网穿透） |
| 被控端开放入站 | ❌ 不需要 | ✅ 需要 |
| 穿越 NAT / 异地 | ✅ 弱网优化 | 看网络 |
| 带宽 / 延迟 | 毫秒级，免费 4K | 取决于链路 |
| CLI 自动化 | uuyc-cli（JSON 输出） | ssh + tmux |
| 多端 | Win/Mac/Android/iOS/TV | 依赖客户端 |

**关键架构属性（已验证）**：UU 远程终端只是"显示通道"；真正的 pi-rpc session 活在被控端 tmux 里、由 launchd 保活。
**UU 断连 / 重连不影响远端 agent 状态**——这是整套方案的可靠性底座。

## 快速开始

### 前置

- Mac A（主控）与 Mac B（被控）都装 **网易 UU 远程**（4.7.0+），登录**同一个网易账号**
- Mac B 勾选"允许本设备被控"，授权辅助功能 + 屏幕录制，建议勾"自动解锁被控端"
- Mac B 装 pi + pi-computer-use + tmux，跑常驻 RPC（见 docs/）

### 第一步：定位 uuyc-cli + 测联通

```bash
source ./find-uuyc-cli.sh
echo "$UUYC_CLI"        # 期望：/Applications/UURemote.app/Contents/Helpers/uuyc-cli
"$UUYC_CLI" echo        # 期望：{"data":{"message":"echo: hello"},"success":true}
"$UUYC_CLI" device list # 列出账号下设备，找 Mac B 的 deviceId
```

### 第二步：连接

```bash
# 方式 1：GUI 远控窗口（可靠，弹 UU 主窗口）
./connect.sh <deviceId>
# 或 device connect 直弹
"$UUYC_CLI" device connect <deviceId>

# 方式 2：CLI 终端（需要 UU 客户端有辅助功能权限，否则秒退——见 docs）
"$UUYC_CLI" term <deviceId>
```

### 第三步：驱动远端 pi（GUI 弹窗的 a1 zsh 里手动跑）

```bash
# 往常驻 pi-rpc 发命令
tmux send-keys -t pi-rpc '{"id":"probe-1","type":"get_state"}' Enter

# 读响应——⚠️ 必须 -S 回看，否则"啥也没有"
tmux capture-pane -t pi-rpc -p -S -200 | grep probe-1
```

### 第四步：自动化 RPC（本机脚本）

```bash
python3 rpc-client.py get_state
python3 rpc-client.py prompt "只读 ls 一下桌面"
```

## 目录结构

```
UU-bridge/
├── README.md            ← 本文件（仓库首页）
├── find-uuyc-cli.sh     # 定位 uuyc-cli 真实路径
├── connect.sh           # 一行连接（GUI 远控）
├── rpc-send.sh          # bash 版 RPC 客户端（tmux relay）
├── rpc-client.py        # Python 版 RPC 客户端
├── checkpoint-6.sh      # CP6.1~6.4 一键验收（不含重启）
├── post-auth-check.sh   # UU 辅助功能授权后首验
├── fix-osascript-tcc.sh # osascript TCC 授权诊断（已知死路，存档）
├── requirements.txt
└── docs/
    └── uu-bridge-skill.md   # Hermes skill 完整版（含全部踩坑）
```

## 验收状态（2026-09-06 实测）

| Checkpoint | 内容 | 状态 |
|---|---|---|
| CP6.1 | UU 通联 + 进 zsh + tmux + 断连重连 | ✅ 通过 |
| CP6.2 | RPC get_state（provider/model 正确） | ✅ 通过 |
| CP6.3 | bash 工具链 + worker 规则生效 | ✅ 通过 |
| CP6.4 | pi-computer-use GUI 链路 | ✅ 通过 |
| CP6.5 | 整机重启恢复 | 🚫 跳过（按需求） |

## 踩坑速查（详细版在 docs/uu-bridge-skill.md）

1. **uuyc-cli Mac 语法 ≠ 官方博客**：Mac 用 `term <id>`，没有 `--device-id`/`--shell`
2. **term 不是持久进程**：真正终端在 UU GUI 内部，只能 GUI 驱动或用户手动
3. **Hermes 的 osascript 无 TCC 授权**：走 GUI 手动路径，别驱动 GUI
4. **tmux capture-pane 要 `-S -200`** 回看才有响应
5. **UU 断连不影响 pi-rpc**：launchd 保活独立于 UU 通道

## 安全说明

- API key 只在 Mac B 的 `~/.pi/agent/auth.json`（chmod 600），**绝不上库**
- 本仓库不含任何密钥；`.gitignore` 已排除 auth/env/log
- 涉及他人电脑时先获得对方明确同意

## 后续 TODO

- [ ] pi-rpc.log 日志轮转
- [ ] 多协作者并发锁（单 pane 单写入者）
- [ ] GUI smoke fixtures 固化
- [ ] CP6.5 重启验收 runbook（独立文件）
