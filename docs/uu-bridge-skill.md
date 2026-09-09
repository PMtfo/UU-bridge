---
name: uu-bridge-skill
description: "通过 UU 端口映射调用远端 pi；按日常、诊断、安装、升级选择最小流程。"
version: 2.1.0-workflow
author: Hermes Agent / Codex
license: MIT
platforms: [macos]
metadata:
  hermes:
    tags: [remote-agent, rpc, pi, uuyc-cli, cross-mac, uu-bridge, port-forward, multi-target]
    category: devops
---

# UU-bridge：按场景执行

流程版本 `2.1.0-workflow`；当前运行包 `2.1.0-multitarget`。两者独立，文档修改不触发远端升级。
支持对象是 pi RPC；不能把 Claude Code/Codex CLI 直接代入 pi 命令。
架构：`uu-task.py → UU TCP 映射 → pi-bridge.py → pi --mode rpc --no-session`。
pi RPC 使用 stdin/stdout JSONL，不监听 TCP。日常入口只用 `uu-task.py`。

## 先选路径，再执行

| 用户需求 | 最小动作 | 完成依据 |
|---|---|---|
| 已配置设备执行任务 | 一次 `uu-task.py "任务"` | 退出码、最终回复；业务完成另看任务验证证据 |
| 检查连接/恢复连接 | 一次 `uu-task.py --check --json`，失败后查对应层 | 本次 UUID 的成功 get_state |
| 首次安装/新增设备 | 本地 prepare → 交付 → 安装 → 映射 → full 验收 → 重启检查 | 包/commit 校验、staged/live RPC、3 次 smoke、重启检查 |
| bridge/安装器/plist/运行版本升级 | prepare → 交付安装 → full 验收；生命周期变化再做重启检查 | 本次变更对应的验证通过 |
| 只改客户端/验收脚本 | prepare，必要时一次 accept | 本地测试及对应协议行为 |
| 只改 README/skill | 校对命令、相对链接及源/安装副本字节一致 | 文档 diff 和同步检查 |
| 多机互调 | 安装对应角色的 `targets.json`，按目标别名运行一次任务 | 目标别名、设备 ID、端口和最终事件匹配 |

普通任务已在同一连接内检查 get_state；不额外串联 nc、--check、smoke。
日常成功后即交付。首次安装/故障诊断才读取 [操作与排障](references/operations.md)；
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

变更记录：2026-09-10 / writer=Codex：2.0.2 → 2.1.0-workflow；
新增场景分流、续接和完成门槛，取消日常重复探针/文档改动全量测试，
纠正 GUI/CLI 历史绝对结论，历史证据下沉，建立单一编辑源。
