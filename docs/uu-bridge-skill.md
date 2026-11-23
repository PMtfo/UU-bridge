---
name: uu-bridge-skill
description: "调用远端 pi：优先同内网直连，否则走 UU 映射；含 launchd/TCC 陷阱与跨机迁移。"
version: 2.2.0-workflow
author: Hermes Agent / Codex / pi
license: MIT
platforms: [macos]
metadata:
  hermes:
    tags: [remote-agent, rpc, pi, uuyc-cli, cross-mac, uu-bridge, port-forward, multi-target, migration]
    category: devops
---

# UU-bridge：按场景执行

流程版本 `2.2.0-workflow`；当前运行包 `2.1.0-multitarget`。两者独立，文档修改不触发远端升级。
支持对象是 pi RPC；不能把 Claude Code/Codex CLI 直接代入 pi 命令。
架构：`uu-task.py → UU TCP 映射 → pi-bridge.py → pi --mode rpc --no-session`。
pi RPC 使用 stdin/stdout JSONL，不监听 TCP。日常入口只用 `uu-task.py`。

> **实战修正（2026-10-15，2.2.0）**：原版把 UU 端口映射当作唯一通道。
> 实测两台机器同处一个内网时，**直连比映射更快且免去 GUI 配置**。
> 另有两类必踩的环境陷阱（launchd 启动失败、`~/Library` 遍历阻塞），
> 详见 [实战经验](references/field-experience.md)。以下三节已并入本文件。

## 通道选择（先做这一步）

| 通道 | 延迟 | 前提 | 适用 |
|---|---|---|---|
| **① 内网直连 RPC** | ~0.9s | 两机同内网互通 | **主力**，默认先试 |
| ② HTTP 代理（队列轮询） | ~1s | 目标机可访问发起机 HTTP 端口 | 传文件、跑任意 shell；① 不可达时替代 |
| ③ UU 映射 + `uu-task.py` | 数秒 | UU 面板已配映射 | 跨网段、需要 UU 身份校验 |
| ④ UU 终端 + OCR | ~10s | UU 终端会话 | **仅救援**：首次部署、①②③ 全不通 |

**判断顺序**：先 `ping <目标 IP>`。通 → 走 ①；不通 → 走 ③。
不要因为文档默认写映射就跳过可达性实测。

① 的做法：目标机上起一个纯标准库 TCP 转发（`0.0.0.0:17004 → 127.0.0.1:7007`），
发起机直接 `socket.create_connection(("<目标 IP>", 17004))`，
同一连接内先 `get_state` 再发 `prompt`，等 `agent_end`。

**风险边界**：① 没有 UU 的身份校验，任何能访问该端口的进程都能驱动远端 pi。
仅限受信内网；跨网段或不可信网络必须回到 ③。

跨机 Agent/Doc 备份由独立分支应用 uu-backup-skill 承担。只有用户当前消息整句为“执行uu-backup”时才启动巡检；异常方案须经用户批准后才修复。搭建、讨论或引用 Skill 时不触发。


## 先选路径，再执行

| 用户需求 | 最小动作 | 完成依据 |
|---|---|---|
| 用户单独发送“执行uu-backup” | 读取 uu-backup-skill，依次执行备份检查、汇报、批准后修复 | 三机回执、具体方案批准与修复后读回 |
| 已配置设备执行任务 | 先 `ping` 目标；通→直连 RPC，不通→`uu-task.py "任务"` | 退出码、最终响应；业务完成另看任务验证证据 |
| 检查连接/恢复连接 | 直连时一次 `get_state`；映射时 `uu-task.py --check --json` | 本次 request id 的成功 get_state |
| 首次安装/新增设备 | bootstrap 通道 → 部署 bridge（**用户会话进程**）→ 直连验收 | 通道建立、进程存活、get_state 成功 |
| bridge/安装器/plist/运行版本升级 | 同首次安装；launchd 报 error 5 就改保活脚本 | 本次变更对应的验证通过 |
| 只改客户端/验收脚本 | prepare，必要时一次 accept | 本地测试及对应协议行为 |
| 只改 README/skill | 校对命令、相对链接及源/安装副本字节一致 | 文档 diff 和同步检查 |
| 多机互调 | 安装对应角色的 `targets.json`，按目标别名运行一次任务 | 目标别名、设备 ID、端口和最终事件匹配 |
| **整机迁移/换机** | 见 [实战经验 §五、六](references/field-experience.md) | 逐目录对比两机一致、路径残留为 0 |

普通任务已在同一连接内检查 get_state；不额外串联 nc、--check、smoke。
日常成功后即交付。首次安装、环境陷阱或故障诊断读 [操作与排障](references/operations.md)；
**遇到 launchd 失败、目录遍历阻塞、无法读屏，或做跨机迁移时，先读
[实战经验](references/field-experience.md)**；
需要历史目标、耗时或部署证据才读取 [现场记录与复盘](references/deployment-records.md)。

## 四机角色与命名目标

四机拓扑固定为：`controller` 是当前 Mac mini，只向外调用；`lz-mini`、`en-air`、
`zh-air` 是三台可被调用且彼此互调的远端。三台远端不配置 `controller`，主控不运行
bridge，因此这里限制的是 UU-bridge 任务调用，不改变 UU 桌面、终端或文件传输权限。

每台发起机器使用 `~/.config/uu-bridge/targets.json`。仓库中的
`configs/targets.<role>.json` 是对应角色配置，复制后使用：

```bash
mkdir -p ~/.config/uu-bridge
cp configs/targets.<role>.json ~/.config/uu-bridge/targets.json
chmod 600 ~/.config/uu-bridge/targets.json
```

配置必须包含 `version=1`、本机角色 `self` 和目标字典；每个目标必须有 UU `device_id`、
`host` 和发起机本地映射 `port`。配置只列允许调用的目标，`self` 即使被手工加入也会被
客户端拒绝。`UU_TARGETS_FILE` 仅用于测试或指定另一份配置。

```bash
python3 uu-task.py --target lz-mini "任务"
python3 uu-task.py --target zh-air --check --json
python3 uu-flow.py accept --target en-air
```

指定 `--target` 后不会读取 `UU_HOST`/`UU_PORT`，未知目标不会回退到 7007；不指定目标时
保留旧的 `UU_HOST`/`UU_PORT` 行为。`--json` 增加 `target`、`target_device_id`、`host`
和 `port`，用于核对路由，不承担身份认证。

## 部署 bridge：必须用用户会话进程（launchd 会失败）

**这是实测踩过的坑，原版未覆盖。**

### 现象

用 launchd 加载 plist 后：plist 显示已加载、7007 在监听，
**但每个 RPC 请求都超时**，bridge 日志显示 `spawned ... out=0` 后 `stdout_drain_timeout`，
而 pi 的 stderr 日志**为空**（最误导人的一点）。

### 根因

```
env: node: No such file or directory
```

launchd 启动的进程 **PATH 被重置**为 `/usr/bin:/bin:/usr/sbin:/sbin`，
plist 里 `EnvironmentVariables.PATH` 声明的路径**未生效**。
pi 的 shebang 是 `#!/usr/bin/env node`，找不到 node → 静默失败。

### 一行诊断

```bash
launchctl submit -l com.test.pathprobe -- /bin/bash -c 'echo $PATH > /tmp/pathprobe.txt'
cat /tmp/pathprobe.txt   # 输出 /usr/bin:/bin:/usr/sbin:/sbin ← plist 里的 PATH 不见了
```

### 正确做法

用**用户会话进程**启动（`nohup`，父进程为 1 也可以）：

```bash
cd "$HOME"
PI_BIN="$HOME/.local/bin/pi" PI_BRIDGE_PORT=7007 \
  nohup /usr/bin/python3 "$HOME/pi-bridge.py" > /tmp/pi-bridge.log 2>&1 &
```

配一个保活循环（launchd 不可用时的替代）：

```bash
while true; do
  lsof -nP -iTCP:7007 -sTCP:LISTEN >/dev/null 2>&1 || start_bridge
  sleep 30
done
```

### 某些机器 launchctl 完全不可用

实测一台 iMac 连最小 plist 都加载不了：

```
launchctl bootstrap gui/501 /tmp/test.plist
→ Bootstrap failed: 5: Input/output error
```

**判断标准**：最小 plist 也加载不了 = launchd 在该机会话下不可用。
**直接改用保活脚本，不要再修 plist。**

## 环境陷阱：禁止无界文件系统扫描

macOS TCC 保护：**未被授予「完全磁盘访问」的进程遍历 `~/Library` 会阻塞而非报错**。

实测后果（很严重，容易误判为 bridge 坏了）：

1. pi 执行 `find /Users/<user>` 时**挂死 24 分钟**
2. 该任务的 pi 会话无法收尾，运行记录永停 `running`
3. 挂死进程**持有目录句柄**，后续 `ls`/`find` 全部排队
4. 新 find 继续堆积，**系统负载 1.4 → 8.96**
5. 两条控制通道（RPC / HTTP 代理）**同时超时**

### 诊断

```bash
for d in ~/Documents ~/Library ~/.agents ~/.pi; do
  printf '%-24s ' "$d"
  perl -e 'alarm 5; exec @ARGV' find "$d" -maxdepth 3 -name '*.json' >/dev/null 2>&1 \
    && echo OK || echo "HANG(exit=$?)"
done
# ~/Library  HANG(exit=142)
```

### 缓解

不要指望「修好 TCC」。用白名单版 find（只扫安全目录、每目录独立超时），
并在全局规则里禁止 `find ~` / `find /Users/<user>` / `find ~/Library`。

**清理挂死进程**：

```bash
pkill -9 -f 'find /Users/<user>'
sleep 2 && uptime   # 负载立即下降、通道立即恢复 = 确认是 find 雪崩
```

### 首次访问需预热

新机器上首次访问受保护目录会弹 TCC 授权框而阻塞。
**迁移后应先手动预热一次**（跑一次 safe-find），避免首个定时任务卡死。

## 锁定目标与中断续接

1. 从用户明确指定的设备开始；首次接入或目标变更时确认 UU 名称/设备 ID，并在目标终端回读用户、主机名、pi/Python/Node 路径。
2. 设备 ID、远端用户名、HOME、服务标签、本地映射端口都现场确认。禁止沿用旧 a1、旧 PID，或用“7007 可连接”证明连接到了指定机器。切换目标时先核对映射归属；不占用其他设备的有效映射，可用另一空闲本地端口。
3. 用户说“已解锁/继续”，只恢复当前阶段：读最近 receipt 和当前目标窗口状态，核实上一条命令是否执行；不重跑 prepare/传包/安装。
4. 记录当前阶段、最后成功证据、唯一下一步、是否已发 prompt、临时进程/文件路径。阶段为：目标确认 → 本地包 → 交付校验 → 安装切换 → 映射 → 验收 → 文档同步 → 交付。
5. 输入密码由用户在目标提示框完成；不读取、打印、落盘或传入命令参数。工具报告“输入成功”不等于命令成功，必须回读结果。

## 日常入口

在实际工具目录运行（本机通常为 `~/Desktop/Hermes/scripts/uu-pi-remote`）：

```bash
python3 uu-task.py "你的任务"
# 只在需要诊断时单独运行：
python3 uu-task.py --check --json
# 新接入设备的快速模型验收：
python3 uu-flow.py accept
```

`UU_HOST`/`UU_PORT` 指向已确认的映射；`UU_TARGETS_FILE` 可指定目标配置文件。
`UU_TIMEOUT` 默认 180 秒且事件不能刷新总时限。
客户端连接默认 10 秒、就绪默认 15 秒；安装探针独立默认 30 秒（`UU_BRIDGE_RPC_CHECK_TIMEOUT`）。
当前 accept 内部就绪上限 10 秒：若只有它冷启动失败，先定位这一差异，不能仅凭“超时”认定 bridge 数据桥坏了。
prompt ACK 仅代表接收；以最终事件和 assistant 错误状态判断结束。当前客户端兼容部分 agent_settled；
发布验收仍严格要求 agent_end，不擅自放宽语义。

| 退出码 | 处理 |
|---|---|
| 0 | RPC/agent 正常完成；任务结果按用户业务标准核验 |
| 2 | 修正本地参数/配置 |
| 3 | prompt 未发送，查连接或 RPC 就绪；修复后可再试 |
| 4 | 明确拒绝、模型/协议错误或需要交互；按类别处理 |
| 5 | prompt 可能已发送，执行状态未知；保留请求 ID，核查副作用后决定，绝不自动重发 |

## 时间和验证纪律

- `prepare` 默认 60 秒；`accept` 默认 30 秒；`accept --full` 默认合计 90 秒。它们是阶段上限，不是交付速度承诺。
- GUI 单条路径连续两次无可验证进展，或五分钟无交付进展，停止该路径。界面明确“不支持”立即换交付方式，不耗尽重试次数。
- 同一失败再次发生前必须有新证据或一个明确变更。不得重复输入相同长命令、盲目重启服务或调用模型猜原因。
- prepare 的缓存已绑定源码、测试、环境与包 hash；不因“收尾再保险”使用 --force。只在缓存本身可疑或明确要求重测时强制。
- 已完成 full，不再加一次 quick；安装器已输出 staged/live GET_STATE_OK，不再手动重复同样的远端探针。重启后的 --check 是独立验收，可执行一次。
- 睡眠/唤醒、关闭全部 UU 连接、专项 UU 重连独立记录。用户要求这些测试时必须完成或报告阻塞；普通接入不自动扩展为全条件可靠性项目。
- 约定验收通过后先同步文档、检查交付范围，再标记完成。发现遗漏继续补齐，不能先宣布完成再探索新步骤。

## 文档真源与收尾

本机源码目录的 `docs/uu-bridge-skill.md` 与 `docs/references/` 是编辑真源；
Hermes 的 `SKILL.md` 与 `references/` 是安装副本；GitHub 是版本化备份。
变更前检查 git status 并备份已安装文件的实际目标；不覆盖他人改动。
从真源同步后用 cmp/哈希逐文件验证，不手工分别修三份。
README 只链接流程，历史部署记录写入 references，不在多处复制滚动的 main commit。

只有明确授权的 GitHub 发布才 commit/push；同一任务已有备份授权时沿用。
先完成全部相关文档，再一次提交；只 stage 任务文件，推送后回读远端分支。
部署 commit、文档 commit、运行版本、流程版本分别记录；文档 commit 不要求远端重新安装。

收尾报告：目标、改动、通过的证据、未测条件、日常命令、备份位置。
清理前盘点本任务拥有的临时进程/产物；保留安装备份、有效包、验收 receipt。
不关闭维持目标映射的唯一 UU 连接。总历时不能当作本轮耗时或处理性能指标。

变更记录：

- 2026-09-10 / writer=Codex：2.0.2 → 2.1.0-workflow；
  新增场景分流、续接和完成门槛，取消日常重复探针/文档改动全量测试，
  纠正 GUI/CLI 历史绝对结论，历史证据下沉，建立单一编辑源。
- 2026-10-15 / writer=pi：2.1.0-workflow → **2.2.0-workflow**（本次为实战修正）；
  新增「通道选择」（同内网直连优先于 UU 映射，实测 0.9s）、
  「部署 bridge 必须用用户会话进程」（launchd 因 PATH 重置导致 pi 静默失败）、
  「禁止无界文件系统扫描」（`~/Library` TCC 阻塞会引发雪崩）；
  修正 operations.md 中「用 typeText 输入」的失效建议；
  排障表新增 4 条实测症状；新增 [实战经验](references/field-experience.md)
  记录跨机迁移工程（路径改写范围与易漏点、会话历史迁移、依赖重建）。
