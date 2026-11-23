# uu-skill：一键安装器

把 UU-bridge 的「skill + 运行时 + 保活」一次装好。

原仓库的 `install-client.sh` / `install-remote.sh` 需要先手工打包、解包、指定角色，
且默认依赖 launchd——而 launchd 在实际机器上**会失败**（见下）。
本目录提供的 `install.sh` 把这些坑都封进去了。

## 快速开始

```bash
# 体检当前机器（只读，随时可跑）
./install.sh --check

# 被调用的机器（bridge 端）
./install.sh bridge --role work-imac --dir ~/Documents/pi

# 发起调用的机器（client 端）
./install.sh client --role lz-mini

# 一次装全（推荐给新机器）
./install.sh all --role work-imac --dir ~/Documents/pi --fwd-port 17004
```

## 命令

| 命令 | 作用 |
|---|---|
| `skill` | 安装 uu-bridge-skill、uu-backup-skill 及 claude/codex 软链 |
| `bridge` | 装 bridge 端（`pi-bridge.py` + 启动脚本 + 保活脚本） |
| `client` | 装 client 端（`uu-task.py` / `uu-flow.py` / `targets.json`） |
| `all` | 以上全部 |
| `--check` | 体检：环境、bridge 文件、服务、launchd、保活、skill |

## 参数

| 参数 | 说明 |
|---|---|
| `--role <name>` | 本机角色名。**不再限定固定的四个**，可用任意名字（如 `work-imac`） |
| `--dir <path>` | bridge 安装目录，默认 `~`。实践中常用 `~/Documents/pi` |
| `--fwd-port <port>` | 同时装局域网转发器（直连模式，默认 17004） |
| `--keepalive` | 用保活脚本（**默认行为**） |
| `--launchd` | 用 launchd（不推荐，见下） |
| `--force` | 覆盖已有配置 |

## 为什么默认不用 launchd

**这是实测踩出来的坑。**

用 launchd 加载 bridge plist 后，plist 显示已加载、端口也在监听，
**但每个 RPC 请求都超时**：

```
[pi-bridge] spawned id=xxx pid=yyy
[pi-bridge] closed id=xxx pid=yyy exit=-9 in=36 out=0 reason=stdout_drain_timeout
```

而 pi 的 stderr 日志**是空的**——最难排查的一点。

根因：

```
env: node: No such file or directory
```

launchd 启动的进程 **PATH 被重置**为 `/usr/bin:/bin:/usr/sbin:/sbin`，
plist 里 `EnvironmentVariables.PATH` 声明的路径**未生效**。
pi 的 shebang 是 `#!/usr/bin/env node`，找不到 node → 静默失败。

一行诊断：

```bash
launchctl submit -l com.test.pathprobe -- /bin/bash -c 'echo $PATH > /tmp/p.txt'
cat /tmp/p.txt   # /usr/bin:/bin:/usr/sbin:/sbin ← plist 里的 PATH 不见了
```

所以本安装器**默认用用户会话进程 + 保活脚本**：

```bash
# 实际启动方式（nohup，父进程为 1 也可以）
PI_BIN=<pi 路径> PI_BRIDGE_PORT=7007 \
  nohup /usr/bin/python3 pi-bridge.py > /tmp/pi-bridge.log 2>&1 &
```

**更极端的情况**：某些机器 `launchctl` 完全不可用，
连最小 plist 都加载不了：

```
launchctl bootstrap gui/501 /tmp/test.plist
Bootstrap failed: 5: Input/output error
```

`--check` 会探测这一点并明确报告。

## 装完会得到什么

单独发送“执行uu-backup”才会启动三机备份检查。备份应用由 `uu-skill/skill/uu-backup-skill/` 安装到同级技能目录，含执行流程、机器映射和只读/修复脚本。\n\n```
<bridge 目录>/
├── pi-bridge.py           # bridge 本体
├── uu-bridge-start.sh     # 启动脚本（用户会话进程方式）
├── uu-keepalive.sh        # 保活循环
└── uu-fwd.py              # 局域网转发器（--fwd-port 时）

~/.agents/skills/uu-bridge-skill/
├── SKILL.md
└── references/
    ├── operations.md
    ├── field-experience.md      # 实战经验（含本文的坑）
    ├── deployment-records.md
    └── retrospective-20260912.md

~/.claude/skills/uu-bridge-skill -> 软链
~/.codex/skills/uu-bridge-skill  -> 软链

~/.local/bin/uu-task.py          # client 端
~/.local/bin/uu-flow.py
~/.config/uu-bridge/targets.json
```

## 直连模式（同内网）

UU 端口映射需要在图形界面手工配置，无 CLI。
两台机器同处一个内网时，用 `--fwd-port` 装一个转发器即可直连：

```bash
# 目标机上
./install.sh bridge --role work-imac --dir ~/Documents/pi --fwd-port 17004

# 发起机上，直接连（实测 0.9 秒响应）
python3 -c "
import socket, json
s = socket.create_connection(('<目标IP>', 17004), timeout=10)
s.sendall((json.dumps({'id':'t1','type':'get_state'}) + '\n').encode())
print(s.recv(4096)[:200])
"
```

**风险**：直连没有 UU 的身份校验，任何能访问该端口的进程都能驱动远端 pi。
仅限受信内网；跨网段或不可信网络必须用 UU 映射。

## 体检项

`--check` 会逐项报告：

- **环境**：user / home / pi 路径 / `which node` / python
- **bridge 文件**：在 `--dir`、`~/`、`~/Documents/pi/` 中查找并显示 sha256
- **服务**：7007（bridge）/ 17650（wecom daemon）/ 17004（fwd）监听状态
- **launchd**：是否加载 + **launchctl 可用性探测**（跑最小 plist）
- **保活**：脚本存在性 + 进程是否在跑
- **skill**：三个 skills 目录的安装与软链状态

## 与仓库其他脚本的关系

| 脚本 | 用途 | 关系 |
|---|---|---|
| `install.sh`（本目录） | 一键装 skill + 运行时 + 保活 | **推荐入口** |
| `../install-client.sh` | 原 client 安装器 | 需先打包解包，角色固定 4 个 |
| `../install-remote.sh` | 原 bridge 安装器 | 依赖 launchd，有已知失败模式 |
| `../uu-flow.py` | prepare / accept 流程编排 | 互补：负责验收，不负责安装 |

原脚本在其适用场景下仍然正确（跨网段、需要严格 manifest 校验的正式发布）。
本安装器面向**新机器快速接入**与**已踩坑场景的规避**。

## 打包分发

`uu-skill/` 是自包含的（含 skill 副本与运行时文件），可直接打包传走：

```bash
tar -czf uu-skill.tar.gz -C uu-skill .
# 目标机：解包后 bash install.sh all --role <名字>
```
