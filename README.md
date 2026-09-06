# UU-bridge — 用网易 UU 远程把远端 Mac 的 pi agent 变成主控端的本地 CLI

> 京君（Sun Jingjun）个人远程 Agent 桥接方案 · 私有仓库
> 2026-09-07 升级：新增「TCP 桥 + UU 端口映射」纯 CLI 主方案，告别 computer-use / GUI relay

## 这是什么

主控端 Mac A（Hermes / 你的脚本）通过 **网易 UU 远程**，把被控端 Mac B 上常驻的
**pi coding agent** 当成一个**本地端口上的服务**来调用——`uu-task.py "任务"` 一条命令
发过去、读回结果。全程 CLI，零 GUI 操作。

```
┌──────────────────────────────┐        ┌──────────────────────────────┐
│ Mac A (主控)                  │        │ Mac B (被控)                  │
│                              │        │                              │
│  uu-task.py "查天气"          │        │  pi-bridge.py (launchd 常驻)  │
│     ↓  JSONL over TCP        │        │   监听 127.0.0.1:7007        │
│  127.0.0.1:7007              │        │     ↓ 每连接 spawn           │
│     ↑                        │        │    pi --mode rpc --no-session│
│  读回 agent_end 结果          │        │     (stdin/stdout ↔ TCP)     │
└──────────┬───────────────────┘        └───────────┬──────────────────┘
           │            UU 端口映射（一次性 GUI 配置）  │
           └──────────── 网易 UU 中继（TCP 隧道）───────┘
```

**核心洞察（2026-09-07）**：pi 的 RPC 是 stdin/stdout 协议（JSONL），**不监听 TCP**。
所以不能直接端口映射 pi 本身。解法是远端跑一个轻量 `pi-bridge.py`，把 TCP 连接桥接到
`pi --mode rpc` 的 stdio，再用 UU 的「端口映射」把桥端口映射到本地。之后主控端就是纯 CLI。

## 两种模式对比

| 维度 | 模式 A：TCP 桥 + 端口映射（**推荐**） | 模式 B：term + tmux relay（旧） |
|---|---|---|
| 日常操作 | `uu-task.py "任务"` 一条命令 | 手动在 UU GUI 弹窗贴 tmux 命令 / computer-use 驱动 |
| 需要 computer-use | ❌ 仅一次性配置端口映射时 | ✅ 每次任务都要 |
| 结果回传 | 脚本直接读 agent_end | 手动 capture-pane + OCR |
| 多任务并发 | 每连接独立 spawn pi | 单 pane 串行 |
| 可脚本化 | ✅ 完全 | ❌ 依赖 GUI 状态 |

## 为什么用 UU 远程而不是 SSH

| 对比项 | UU 远程 | 直接 SSH |
|---|---|---|
| 被控端公网 IP / 入站 | ❌ 不需要（网易中转 + 端口映射） | ✅ 需要 |
| 穿越 NAT / 异地 | ✅ 弱网优化 | 看网络 |
| CLI 自动化 | ✅ uuyc-cli + 端口映射（均 JSON/纯 TCP） | ssh + tmux |
| 多端 | Win/Mac/Android/iOS/TV | 依赖客户端 |

**可靠性底座（已验证）**：pi-bridge 由 launchd 保活，独立于 UU 通道。UU 断连/重连不影响远端 agent。

## 快速开始（模式 A：纯 CLI）

### 一次性部署

**1. 远端 Mac B 部署 pi-bridge（常驻）**

```bash
# 把 pi-bridge.py 传到 Mac B（如 /Users/a1/pi-bridge.py）
# 语法检查 + 启动
python3 -m py_compile /Users/a1/pi-bridge.py
nohup python3 /Users/a1/pi-bridge.py > /tmp/pi-bridge.log 2>&1 &
# 验证监听
lsof -iTCP:7007 -sTCP:LISTEN -n -P   # 期望 127.0.0.1:7007 (LISTEN)

# 或装 launchd（com.uu.pi-bridge.plist，改 PI_BIN 路径后）
cp com.uu.pi-bridge.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.uu.pi-bridge.plist
```

**2. 主控端配置 UU 端口映射（唯一一次 GUI 操作）**

- UU 主界面 → 目标设备卡片 →「更多」→「端口映射」→「+ 添加」
- 名称 `pi-bridge`，本地端口 `7007`，目标地址 `127.0.0.1`，目标端口 `7007`
- 点「保存后立即启用」

> ⚠️ 实测坑：UU 端口映射面板的「保存后立即启用」按钮对 AX 树不可见、对合成鼠标点击不响应。
> **这一步请手动点一下**（一次性，不值得为它写 computer-use）。详见 docs 踩坑。

**3. 验证本地端口已映射**

```bash
nc -z 127.0.0.1 7007 && echo OPEN   # 期望 OPEN
```

### 日常使用（纯 CLI，零 GUI）

```bash
# 查天气
python3 uu-task.py "查一下今天北京天气，用中文回答"

# 任意任务
python3 uu-task.py "只读 ls 一下 ~/Desktop 前 5 个文件"
UU_PORT=17007 python3 uu-task.py "..."   # 指定端口
UU_TIMEOUT=300 python3 uu-task.py "..."  # 指定超时
```

## 目录结构

```
UU-bridge/
├── README.md                ← 本文件
├── pi-bridge.py             ← 远端 TCP→pi RPC 桥（模式 A 核心，launchd 常驻）
├── uu-task.py               ← 主控端 CLI 客户端（模式 A 核心）
├── com.uu.pi-bridge.plist   ← 远端 launchd 常驻配置
├── find-uuyc-cli.sh         # 定位 uuyc-cli 真实路径
├── connect.sh               # 一行连接（模式 B / GUI 远控）
├── rpc-send.sh              # bash 版 RPC 客户端（模式 B / tmux relay）
├── rpc-client.py            # Python 版 RPC 客户端（模式 B）
├── checkpoint-6.sh          # CP6.1~6.4 验收（模式 B 链路）
├── post-auth-check.sh       # UU 辅助功能授权后首验
├── fix-osascript-tcc.sh     # osascript TCC 诊断（已知死路，存档）
├── requirements.txt
└── docs/
    └── uu-bridge-skill.md   # Hermes skill 完整版（含全部踩坑）
```

## 验收状态

| 阶段 | 内容 | 状态 |
|---|---|---|
| CP6.1~6.4 | 模式 B（term+tmux）通联/RPC/工具/GUI 链路 | ✅ 2026-09-06 通过 |
| 模式 A 部署 | 远端 pi-bridge 部署 + 监听 7007 | ✅ 2026-09-07 通过 |
| 模式 A 端口映射 | UU 端口映射配置 | ⏳ 卡在「保存后立即启用」按钮（AX 不可见 + 合成点击无效，建议手动点） |
| 模式 A 端到端 | uu-task.py 发任务读结果 | ⏳ 待端口映射完成后验证 |

## 踩坑速查（详细版在 docs/uu-bridge-skill.md）

1. **pi RPC 不监听 TCP**：stdio 协议，必须 pi-bridge.py 桥接后才能端口映射
2. **uuyc-cli Mac 语法 ≠ 官方博客**：Mac 用 `term <id>`，无 `--device-id`/`--shell`
3. **term 不是持久进程**：真正终端在 UU GUI 内部（模式 B 才用）
4. **UU 端口映射是 GUI 功能，uuyc-cli 无子命令**：只能 GUI 配一次
5. **端口映射「保存后立即启用」按钮 AX 不可见 + 合成点击无效**：手动点，别写 computer-use
6. **远端部署大文件**：用 heredoc 按行分段粘贴（`cat >> file << 'EOF'`），别用超长单行 base64（被截断）也不要在词中间切分（拆坏单词）
7. **cua-driver type_text 标点转全角**：用 clipboard_write + Cmd+V 粘贴代替
8. **剪贴板并发覆盖**：粘贴前 pbpaste 验证内容
9. **端口映射关闭面板后映射是否持续**：依赖 UU 连接保持（详见官方 FAQ）

## 安全说明

- API key 只在 Mac B 的 `~/.pi/agent/auth.json`（chmod 600），**绝不上库**
- pi-bridge 只监听 127.0.0.1（不对外网），端口映射也只映射到本地 127.0.0.1
- 本仓库不含任何密钥；`.gitignore` 已排除 auth/env/log
- 涉及他人电脑时先获得对方明确同意

## 后续 TODO

- [ ] 模式 A 端到端验收（端口映射保存后）
- [ ] pi-bridge.log 日志轮转
- [ ] 多协作者并发锁
- [ ] CP6.5 重启验收 runbook
