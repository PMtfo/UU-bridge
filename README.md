# UU-bridge：同步可靠版

[![test](https://github.com/PMtfo/UU-bridge/actions/workflows/test.yml/badge.svg)](https://github.com/PMtfo/UU-bridge/actions/workflows/test.yml)

> **非官方项目**：与网易 UU、Apple 官方无关。
>
> **安全边界**：bridge 会把远端任务交给目标 Mac 上的 pi 执行，等价于远程命令执行；只应把 loopback 映射给可信设备，不要把端口暴露到公网。

流程入口与分流规则以 [uu-bridge-skill](docs/uu-bridge-skill.md) 为准（流程版本 2.1.0-workflow；运行包为 2.1.0-multitarget）。
首次安装/排障按需读 [操作参考](docs/references/operations.md)，历史验证和本轮教训见 [现场记录](docs/references/deployment-records.md)。
最新四机进度、经验复盘与续接清单见 [2026-09-12 阶段复盘](docs/references/retrospective-20260912.md)；其中状态为最后已知记录，非实时在线保证。
通过 UU 原生终端核验多台 Mac 的服务和仓库状态，见 [跨机只读核验实战](docs/references/cross-mac-readonly-audit.md)。
先选日常任务、诊断、安装或升级；文档改动仅校对/同步，不重新部署或重复调用模型。

## 快速开始（外部使用者）

前置：两台 macOS（或一台 Mac + UU 端口映射）；网易 UU 客户端与 `uuyc-cli`；Python ≥ 3.9；目标 Mac 上安装 `pi` CLI（`npm i -g @earendil-works/pi-coding-agent`）。

```bash
git clone https://github.com/PMtfo/UU-bridge.git
cd UU-bridge
cp configs/targets.controller.json ~/.config/uu-bridge/targets.json   # 按你的设备 ID/端口改
python3 uu-flow.py prepare
python3 uu-task.py --target <role> "只回复 OK"
```

角色名不是固定的：`configs/targets.<role>.json` 可以按你的机器命名，安装脚本按同名配置安装。

这个目录提供一条纯 CLI 的同步调用链：Mac A 上的 `uu-task.py` 通过网易 UU
端口映射，把任务交给 Mac B 登录用户的 `pi-bridge.py`，bridge 再为每条
连接启动一个 `pi --mode rpc --no-session`，最后把 JSONL 事件原样传回。

```text
Mac A: uu-task.py
  │ JSONL/TCP
  ▼
UU 本地映射 127.0.0.1:7007
  │
  ▼
Mac B: 127.0.0.1:7007 → pi-bridge → pi RPC stdin/stdout
```

bridge 只绑定 Mac B 的 loopback；它不对公网开放端口。UU 是传输层，不是
pi RPC 服务本身。Mac B 默认需要目标用户已登录，当前版本不承诺无人登录时可用。

四机模式下，当前 Mac mini 角色为 `controller`，只运行客户端；三台远端角色为
`lz-mini`、`en-air`、`zh-air`，运行 bridge 并只配置另外两台为目标。角色配置在
`configs/targets.<role>.json`，复制为 `~/.config/uu-bridge/targets.json` 后按别名调用：

```bash
cp configs/targets.controller.json ~/.config/uu-bridge/targets.json
python3 uu-task.py --target lz-mini "任务"
python3 uu-task.py --target zh-air --check --json
```

指定 `--target` 时使用配置中的本地映射端口，不读取 `UU_HOST`/`UU_PORT`，也不会回退到
默认 7007；不指定目标时保持单目标兼容模式。`device_id` 只用于路由核对，不是认证。

## 日常使用

```bash
cd /path/to/UU-bridge   # 换成你的 clone 目录

# 仅诊断时使用；普通任务内置此检查，不需要先额外执行
python3 uu-task.py --check

# 同步执行一个任务；stdout 只有最终 assistant 回复
python3 uu-task.py "只读检查目标目录并汇报结果"

# 给 Hermes/Codex 编排使用机器可读结果
python3 uu-task.py --json "只回复 UU_BRIDGE_SMOKE_OK"
```

可覆盖的环境变量：

| 变量 | 默认值 | 作用 |
|---|---:|---|
| `UU_HOST` | `127.0.0.1` | Mac A 本地映射地址 |
| `UU_PORT` | `7007` | Mac A 本地映射端口 |
| `UU_TIMEOUT` | `180` | 从调用开始计算的任务总时限，使用 monotonic clock |
| `UU_CONNECT_TIMEOUT` | `10` | 单次连接时限 |
| `UU_READY_TIMEOUT` | `15` | `get_state` RPC 就绪时限 |
| `UU_BRIDGE_RPC_CHECK_TIMEOUT` | `30` | 远端安装器 staged/live `get_state` 探针时限 |
| `UU_TARGETS_FILE` | `~/.config/uu-bridge/targets.json` | 命名目标配置文件 |

普通任务的顺序固定为：建立连接 → 带 UUID 的 `get_state` → 同一连接发送一次
`prompt` → 等待当前会话的 `agent_end`（兼容已确认有 assistant 文本的
`agent_settled`）→ 输出最后一条 assistant 消息。就绪阶段失败最多重新连接
一次；prompt 已发送以后绝不自动重发。

退出码固定如下：

| 退出码 | 含义 |
|---:|---|
| `0` | RPC/任务正常完成 |
| `2` | 参数或本地配置错误 |
| `3` | 连接或 RPC 就绪失败，尚未发送 prompt |
| `4` | bridge 明确拒绝、模型错误、协议错误或需要交互 |
| `5` | prompt 已发送后超时、断线或 EOF，执行状态未知 |

`--json` 的字段包括 `request_id`、`mode`、`status`、`phase`、`elapsed_s`、
`result`、`error`、`terminal_event`，以及命名目标的 `target`、`target_device_id`、
`host`、`port`。退出码 5 意味着不能安全判断远端是否
已经产生副作用；调用方不得看到 5 就自动再次发送同一任务。

## 一次部署

### 快速路径（2026-09-09）

日常直接运行 `python3 uu-task.py "任务"` 或 `python3 uu-task.py --target lz-mini "任务"`，它已有同会话 `get_state`，不需要每次先跑
`--check`、重启服务、重传部署包或重做三次 smoke。连接异常时才单独使用 `--check`。

```bash
# 本地准备：语法 + 全套离线测试 + 打包 + 包内逐字节校验，一条命令
python3 uu-flow.py prepare
# 快速运行验收：一次新任务（已包含同会话 get_state），默认总预算 30 秒
python3 uu-flow.py accept
# 发布的模型验收：三个独立任务，默认合计 90 秒，首个失败就停止
python3 uu-flow.py accept --full
```

`prepare` 默认预算 60 秒，只测试一次源码快照，然后打包同一份字节。源码、测试、
打包器、Python 或运行平台/PATH 改变会使缓存失效；命中缓存前还会重新校验包 SHA-256。
可用 `prepare --force` 强制重测。README/skill 文案变化不要求重复代码测试。
缓存只证明本地测试，不复用远端健康状态。`--budget 秒数` 可覆盖总预算；超时收尾最多
另留约 1 秒终止本地子进程。返回 5 仍表示远端执行状态未知，绝不自动重发。

报告保存到 `dist/receipts/`，含每步耗时、退出码、request ID、精确标记匹配和终止事件；
验收严格要求 `agent_end`。不保存任务过程或模型完整输出。新包名含源码指纹及唯一后缀，
不覆盖旧包；只传 `prepare` 成功报告的 `package`，按 `package_sha256` 在 Mac B 校验后安装。
`build-package.sh` 是底层构建器，不单独代表测试通过；新包不包含 macOS `._*` 元数据。

变更范围决定后续动作：只改 Mac A 客户端/验收脚本就不部署 Mac B；只有 bridge、
安装器、plist 或版本内容改变才走传包和切换。`accept --full` 只覆盖三次模型任务，
不替代首次部署的重启、UU 重连和睡眠/唤醒等专项验收。

耗时与历史目标证据统一存放在上述现场记录中，不将一次观测当作性能保证。
失败包和失败 receipt 不能作为安装依据。
先在 Mac A 完成本地测试，再传部署包。GitHub 不是所有部署的依赖；
若已知目标不支持 UU 文件传输、且有仓库访问权限，可以直接选择已验证 commit 的 Git 交付。

```bash
cd /path/to/UU-bridge   # 换成你的 clone 目录
python3 uu-flow.py prepare
```

`build-package.sh` 生成包含以下内容的单个 tar 包：

- `pi-bridge.py`：远端 bridge；
- `install-remote.sh`：预检、暂存、切换、回滚和 launchd 安装器；
- `install-client.sh`、`uu-task.py`、`uu-flow.py`：发起机客户端及本地流程工具；
- `configs/targets.<role>.json`：`controller`、`lz-mini`、`en-air`、`zh-air` 四份目标配置；
- `com.uu.pi-bridge.plist.in`：带实际路径占位符的 LaunchAgent 模板；
- `VERSION` 与 `manifest.sha256`：版本和字节校验。

文件传输可用时，用 UU 把 tar 包**一次**放到 Mac B，例如 `/tmp/`。不要再通过
GUI 终端逐段粘贴源码或长 base64。远端终端只执行短命令：

不要把已经映射到 7007 的业务 TCP 端口临时改成“文件接收器”来传包：UU
可能先发空连接探测，接收器会误把探测当成上传并生成 0 字节文件；本地
`sendall` 返回也不能证明远端收到了字节。使用 UU 文件传输时，在远端
回读外层 tar 包 SHA-256 后才解压/安装；Git 交付则核对已测试的 commit、源码文件 hash 与包内 manifest。

```bash
mkdir -p /tmp/uu-pi-remote-install
tar -xzf /tmp/uu-pi-remote-2.1.0-multitarget.tar.gz -C /tmp/uu-pi-remote-install
/tmp/uu-pi-remote-install/install-remote.sh /tmp/uu-pi-remote-install
```

安装器会按以下顺序工作（安装探针默认给真实 pi 冷启动 30 秒，必要时可用
`UU_BRIDGE_RPC_CHECK_TIMEOUT` 调小或调大）：

1. 验证当前登录用户、HOME、部署包 hash、Python 编译、plist 和真实 Python/pi/Node 路径；
2. 用临时端口启动**暂存版** bridge，直接发送 `get_state`，通过后才允许切换；
3. 读取 7007 的监听归属，只会处理命令行明确包含当前用户 `HOME/pi-bridge.py` 的旧进程；其他占用者直接中止；
4. 备份实际解析到的 `HOME/pi-bridge.py`、`~/Library/LaunchAgents/com.uu.pi-bridge.plist` 和运行时路径；
5. 将版本保存到 `~/.local/share/uu-bridge/releases/<VERSION>/`，再原子替换 live 文件和 plist；
6. 用当前用户的 LaunchAgent `gui/<uid>/com.uu.pi-bridge` 启动，验证 7007 监听和 live `get_state`；
7. live 探针失败时恢复备份并重新 bootstrap，安装器返回失败，不把切换失败伪装成成功。

当前 LaunchAgent 模板不声明 `ProcessType=Background`，该配置随最终修订一起通过了现场验收。但此前同时改变了多项因素，尚无单变量对照证明它就是启动或 stdout 异常的根因。不要只用交互式 shell 成功来替代 LaunchAgent 验收。

安装器输出的 `backup=...` 是本次回滚依据，必须保留。它不承诺 sleep、UU
客户端退出、映射面板关闭后的永久在线；这些是验收条件，不是静态配置可以
推断的结论。

GUI 连续两次没有可验证进展，或五分钟无交付进展，就停止该路径；
明确“不支持”则立即切换。已有仓库权限时走已验证 commit 的 Git 交付，
否则交付人工传包步骤。完整性校验通过前不要执行替换命令。

## bridge 的可靠性约束

- 默认最多两个活动连接，超限立即返回 `code=busy`，不排队；
- 每连接记录随机连接 ID、pi PID、退出码、输入/输出字节数和关闭原因，不记录任务正文；
- pi 的 stderr 由独立线程排空到 `/tmp/pi-bridge-pi.stderr.log`，文件上限默认 1 MiB，启动时滚动一次；
- 客户端半关闭写端后，bridge 关闭 pi stdin，但继续按 stdout EOF 排空；排空宽限默认 10 秒；
- pi 使用独立进程组。关闭时先 SIGTERM，等待 3 秒，再 SIGKILL，并再次 `wait()` 回收；
- 无首条 JSONL 请求的连接 15 秒回收；向失联客户端写回的阻塞有 10 秒上限；
- 服务收到 SIGTERM/SIGINT 时关闭活动连接并回收连接线程和 pi 子进程；
- bridge 不替任务撤销已经发生的文件修改、网络请求或其他外部副作用。

bridge 日志：

```text
/tmp/pi-bridge.log              # 监听、连接、spawn、关闭原因和计数
/tmp/pi-bridge.err.log          # bridge 自身 stderr
/tmp/pi-bridge-pi.stderr.log    # pi stderr，有大小上限
```

## 验收顺序

### Mac A 本地

```bash
python3 uu-flow.py prepare
```

测试覆盖假 pi 的同连接双请求、分包/中文、半关闭、busy、spawn 失败、就绪
阶段单次重连、prompt 后超时退出码 5、agent_end 在服务端保持连接时立即返回、
prompt 后损坏 JSON、需要交互和“不发送第二次 prompt”。

### Mac B 本机

```bash
python3 -m py_compile "$HOME/pi-bridge.py"
launchctl print gui/$(id -u)/com.uu.pi-bridge
lsof -nP -iTCP:7007 -sTCP:LISTEN
```

这些命令用于诊断；正常安装以安装器已有的 staged/live `GET_STATE_OK` 为准，
不在收尾重复运行相同探针，也不把端口监听当作 RPC 成功。

### 跨 UU

```bash
python3 uu-flow.py accept --full
```

三个无副作用任务都应退出 0，返回预期标记；客户端在最终事件后约 1 秒内
结束。重启 bridge、受控重连 UU 后再次执行 `--check`。关闭映射、保留连接、
睡眠唤醒分别记录实际行为，不把一次配置成功推断为永久在线。

## 故障定位

1. `--check` 退出 3：先确认 Mac A `127.0.0.1:7007` 可连接，再看 UU 映射方向和 Mac B 的 `lsof`；不要先重启模型。
2. bridge 没有 `connection id=...`：只有 TCP 握手或 UU 数据没有转发到服务，查 UU 映射复用/方向。
3. 有 connection 但 `spawn failed`：看 `PI_BIN`、Python、Node、HOME 和 launchd 的 PATH；错误现在会回到客户端，不再静默吞掉。
4. `--check` 成功、任务退出 4：问题在 pi RPC/模型/交互或协议层，查 `/tmp/pi-bridge-pi.stderr.log` 和对应连接 ID。
5. 任务退出 5：prompt 已发送，状态未知。保留 `request_id`、时间和 bridge 日志，先人工判断副作用，不自动重发。
6. 7007 被其他 PID 占用：安装器会中止；只在确认属于目标当前用户的旧 bridge 后才停止，不杀未知服务。

## 文件角色

| 文件 | 角色 |
|---|---|
| `uu-task.py` | Mac A 日常同步 CLI、`--check`、`--json`、稳定退出码 |
| `uu-flow.py` | Mac A 准备/验收编排；复用既有客户端，不增加另一套 RPC |
| `configs/targets.<role>.json` | 四个角色的允许目标和本地映射端口配置 |
| `pi-bridge.py` | Mac B TCP ↔ pi stdio bridge |
| `install-remote.sh` | Mac B 预检、暂存探针、备份、launchd 切换和回滚 |
| `build-package.sh` | Mac A 构建版本化 hash 部署包 |
| `com.uu.pi-bridge.plist.in` | launchd 模板；安装器解析实际路径 |
| `test_uu_bridge.py` | 无 UU、无真实模型的本地验收 |
| `test_uu_flow.py` | 缓存失效、包字节一致、预算、失败即停和不重发测试 |
| `rpc-client.py`、`rpc-send.sh`、`checkpoint-6.sh` | **历史 tmux 维护工具**，不作为新的 TCP 日常入口 |

本版明确不建设持久任务队列、断线续跑、自动重试、多机调度，也不以旧
tmux session 的存活作为新的 TCP 健康证据。

## 仓库结构

共 **52 个受控文件**：37 个主文件 + `uu-skill/` 安装包 15 个（`git ls-files` 实测）。

```text
.
├── pi-bridge.py                        # Mac B 侧 bridge：每条连接启动 pi --mode rpc --no-session
├── uu-task.py                          # Mac A 侧客户端：单次任务同步调用（--target/--check/--json）
├── uu-flow.py                          # 多步流程编排（流程版本 2.1.0-workflow）
├── rpc-client.py / rpc-send.sh         # 低层 RPC 调试入口
├── connect.sh                          # 建立/校验 UU 端口映射连接
├── configs/                            # 5：角色化目标配置
│   ├── README.md
│   └── targets.{controller,lz-mini,en-air,zh-air}.json
├── install-client.sh / install-remote.sh   # 客户端 / bridge 端安装
├── com.uu.pi-bridge.plist.in           # launchd 常驻模板（安装器现场渲染）
├── build-package.sh                    # 打运行包（2.1.0-multitarget）
├── checkpoint-6.sh                     # 分阶段自检
├── find-uuyc-cli.sh                    # 定位网易 UU CLI
├── fix-osascript-tcc.sh                # 修复 osascript TCC 授权
├── post-auth-check.sh                  # 授权后连通性复核
├── test_uu_bridge.py / test_uu_flow.py # 单元测试
├── fixtures/fake-pi-rpc.py             # 测试替身，避免真调 pi
├── requirements.txt / VERSION
├── docs/
│   ├── uu-bridge-skill.md              # Skill 化使用说明
│   └── references/                     # 5：operations、deployment-records、field-experience、
│                                       #    retrospective-20260912、cross-mac-readonly-audit
├── README.md
├── .gitignore
├── .github/workflows/test.yml          # CI：单元测试 + gitleaks
├── .gitleaks.toml
├── LICENSE / SECURITY.md / CONTRIBUTING.md
└── uu-skill/                           # 15：一键安装包（skill + 运行时 + 保活）
```

分桶求和：根文件 24 + `configs/` 5 + `docs/` 6 + `fixtures/` 1 + `.github/` 1 = 37 ✓（`uu-skill/` 另 15）

`checkpoint-6.sh`、`find-uuyc-cli.sh`、`fix-osascript-tcc.sh` 是作者环境的排障脚本，不属于通用安装路径；普通使用者只需 `uu-flow.py prepare`，再按部署形态选择 `install-client.sh` / `install-remote.sh` 或 `uu-skill/install.sh`。

## 安全边界

- bridge 只绑定 Mac B 的 loopback，不对公网开放；网易 UU 只承担端口映射的传输层，本身不是 pi RPC 服务。
- Mac B 需要目标用户处于已登录状态；不承诺无人登录时可用。
- `device_id` 仅用于路由核对，不是认证凭据。
- `docs/references/` 中记录的部署与复盘状态是「最后已知记录」，不是实时在线保证；文档改动只做校对与同步，不触发重新部署或重复调用模型。

## 许可

MIT，见 [LICENSE](LICENSE)。安全问题见 [SECURITY.md](SECURITY.md)，贡献方式见 [CONTRIBUTING.md](CONTRIBUTING.md)。
