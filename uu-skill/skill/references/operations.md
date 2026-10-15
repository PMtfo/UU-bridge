# UU 操作与排障

writer=Codex；2026-09-10。首次安装、升级和故障时按需读取。主入口见 ../uu-bridge-skill.md（安装副本为 ../SKILL.md）。

## 首次安装/运行包升级

1. **本地准备一次**：在工具目录运行 `python3 uu-flow.py prepare`。保存成功报告的 package、package_sha256、source_sha256；命中缓存仍会验证包字节。运行文件没变则不触发远端切换。
2. **目标预检一次**：确认 UU 设备及映射归属；目标终端回读 `id -un`、`hostname`、`command -v python3`、`command -v pi`、`command -v node` 和 7007 监听归属。目标默认已登录；用户可用 UU_BRIDGE_EXPECTED_USER 约束安装器。动态用户名检查不能代替设备身份检查。
3. **选择可用的交付渠道**：
   - 已证实 UU 文件传输可用：一次传 prepare 输出的完整包，目标回读外层 SHA-256，匹配后才解压。
   - 已知文件传输不支持、且目标已有私有仓库访问能力：直接用已验证 commit 的 Git 交付，不先重试已知不可用的 GUI。
   - 渠道未知：各做一次有界能力探测；不主动配置新认证、暴露令牌或把业务端口改成文件接收器。
4. **Git 交付的完整性**：记录本地测试对应的代码 commit，克隆到本任务唯一临时目录，回读目标 HEAD 与预期 commit 相等。不直接信任会移动的 main；浅克隆拿到其他 commit 时先 fetch/checkout 指定 commit并回读，成功前不构建安装。逐文件核对目标 RELEASE_FILES 与测试源码 hash；在目标用 build-package.sh 构建包并验证 manifest。目标重建 tar 可能因时间戳与本地外层 hash 不同，不能据此忽略包内文件差异。
5. **暂存并安装**：用 mktemp -d 创建唯一解压目录；解压已校验包，调用该目录的 install-remote.sh 并传入该目录绝对路径。模板命令中的路径/commit 必须替换为本轮实际值，禁止原样执行 YYYYMMDD 或占位符。
6. **安装器现有门禁**：manifest、Python 编译、实际路径、plist → 临时端口 staged get_state → 备份 → 原子切换 → launchd → 正式端口 live get_state。默认每个 RPC 探针 30 秒。若预检失败，停止；未通过前不能手工复制文件到 live。
7. **归属与回滚**：安装输出 backup 路径是回滚依据。只处理已确认的旧 bridge/服务，不能用历史 PID 或模糊进程名 kill。live 失败必须核对回滚输出和旧服务状态，不把“尝试回滚”报告为“已恢复”。
8. **映射与验收**：核对目标地址 127.0.0.1、目标端口 7007、本地端口、设备名、开关与状态。运行一次 accept --full；它已含三次同会话 get_state。首次安装再按实际 UID 执行 launchctl kickstart -k，跨 UU --check 一次。记录 service/backup/live hash/receipt；不再附加同义探针。
9. **持久性边界**：保留当前有效连接。专项 UU 重连/关闭面板/全部断开/睡眠唤醒是否通过分别记录；历史机器的结果不迁移到新机器。

## 四机拓扑与九条映射

本用户拓扑中，当前 Mac mini 是 `controller`，只运行客户端；三台远端分别是
`lz-mini`、`en-air`、`zh-air`，都运行 bridge，并且只配置另外两个远端为目标。
不要为 controller 安装 bridge，也不要创建指向 controller 的映射。

三台 bridge 都监听目标机的 `127.0.0.1:7007`。每台发起机按目标固定使用本地端口：

| 目标别名 | UU device ID | 发起机本地端口 |
|---|---|---:|
| `lz-mini` | `aeawtpiqmiavo3x6` | `17001` |
| `en-air` | `aeawufjjc4azt6ue` | `17002` |
| `zh-air` | `aeawuejj2iaznrk6` | `17003` |

每台发起机把仓库中对应的 `configs/targets.<role>.json` 复制为
`~/.config/uu-bridge/targets.json`。完整配置只列允许的目标；复制后执行一次
`python3 uu-task.py --target <alias> --check --json`，确认 JSON 中的目标别名、设备 ID
和本地端口匹配。`--target` 选择配置项后不会回退到 7007。

映射配置顺序为：先在 controller 上新增到三台远端的三条映射，再在 lz-mini、en-air、
zh-air 各新增到其余两台的两条映射；每条都核对设备名称、device ID、目标地址
`127.0.0.1`、目标端口 `7007`、本地端口和成功状态。现有 controller 的 7007 旧映射
可以保留作兼容入口，但命名目标使用 17001/17002/17003。

九条方向完成后运行九次无副作用 smoke，每个发起机只执行目标别名对应的一次命令：

```bash
python3 uu-task.py --target <alias> --json "只回复 <唯一标记>，不要调用工具，不要读写文件。"
```

结果必须同时满足目标路由字段正确、精确标记匹配、`agent_end` 和退出码 0。任一方向
失败只定位该方向的 UU 映射、目标 bridge 日志或 pi，不重装其他已通过方向。

## GUI 与 CLI 操作

- 先读当前已安装工具帮助，不混用工具版本的参数名。2026-09-10 成功使用的是 `uuyc-cli term open <device-id>` / `term exit <device-id>`；这里的尖括号必须换成目标 ID。
- 本机 helper 路径为 /Applications/UURemote.app/Contents/Helpers/uuyc-cli；不同机器先定位实际路径。本轮帮助未提供端口映射子命令，映射需要 UI。
- 每次输入前确认当前窗口属于目标设备、终端在提示符；打开弹窗/切换窗口后重新读取 UI。不能根据上一张图继续盲打。
- **修正（2026-10-15，实测）**：AX typeText 向 UU 终端输入会**改写特殊字符**（`sw_vers -productVersion` → `swvers-em**V=`）。**不要用 typeText 发命令**。
  可靠做法：本机 `printf '%s' "<命令>" | pbcopy`，再在远端窗口 `Cmd+V` + `Return`；
  长命令一律 base64：`echo <b64> | base64 -d > /tmp/x.sh && bash /tmp/x.sh`。
- **输出同样读不到**：UU 终端是视频流渲染，AX 树无终端文本，剪贴板只单向同步（本机→远端）。
  需读回时用「截图 + OCR」（需屏幕录制权限），或改用 HTTP 代理通道让远端主动回报，
  见 [实战经验](field-experience.md) §四。
- 早期 cua-driver 的“保存按钮不可操作”仅是当时工具证据。本轮已能完成 GUI 保存并回读成功；优先使用当前 UI 证据及工具 schema，不固化“永远只能手动”。
- GUI 两次无进展或五分钟无传输进展，停止该路径；需要人工解锁/选择文件时明确告知所在阶段。收到“继续”后检查实际状态，不重开全部窗口。

## 按失败层定位（每步只查必要证据）

| 症状 | 下一项证据 | 判断与动作 |
|---|---|---|
| TCP 连接失败 | UU 目标在线、映射目标/端口/开关、远端监听 | 无监听查服务；有监听查映射。不要先启动模型 |
| TCP 连上但没有 RPC | 同一时间段 /tmp/pi-bridge.log 的 connection/spawn | 没 connection 查 UU 转发；有 connection 才检查 bridge/pi |
| **监听正常、每个请求都超时** | `ps eww -p <bridge pid>` 看实际 PATH；`launchctl submit` 探针 | **launchd 启动的 bridge 会因 PATH 被重置而失败**（pi 的 `#!/usr/bin/env node` 找不到 node）。改用用户会话进程 + 保活脚本，见 [实战经验](field-experience.md) §二 |
| launchctl bootstrap/load 报 `5: Input/output error` | 用最小 plist 复测 | 最小 plist 也失败 = launchd 在该机不可用。放弃 plist，直接用保活脚本 |
| **两个通道同时卡死、负载飙升** | `uptime`；`ps -eo pid,etime,command \| grep find` | `~/Library` 遍历触发 TCC 阻塞 → 挂死进程持句柄 → 雪崩。`pkill -9 -f 'find /Users/<user>'` 后负载应立即回落；再加全局规则禁止无界扫描，见 [实战经验](field-experience.md) §三 |
| 任务执行到一半停住、运行记录永停 running | 任务会话最后几条消息；找挂死的 shell 命令 | 同上：多半是 pi 自己发起了无界 find/grep。清理后任务会自己收尾 |
| spawn 失败或就绪超时 | pi PID/退出码、/tmp/pi-bridge-pi.stderr.log、实际 PATH | 启动错误按报错修；进程仍启动中时核对冷启动与探针时限 |
| staged probe 失败 | 安装阶段、临时端口归属与 pi stderr | 正式服务尚未切换；一次有界直接 get_state 有助区分 pi 与 bridge |
| 本机 RPC 正常、跨 UU 失败 | 映射方向、目标设备、连接保留条件 | 修映射，不反复重装 bridge |
| get_state 成功、任务失败 | 客户端 error.category 和对应连接时间/PID | 模型/协议/交互层按错误处理；账号/配额问题不靠重启解决 |
| prompt 后断线/超时/异常 EOF | 请求 ID、发出时间、远端副作用证据 | 状态未知；禁止自动重发，必要时交由用户判断 |
| 客户端成功、日志 tcp_write_error | 最终事件与关闭时间是否对应同一连接 | 可能是客户端收完结果后的收尾噪声；保留记录，不据此否定成功或一律忽略 |

日志路径：/tmp/pi-bridge.log、/tmp/pi-bridge.err.log、/tmp/pi-bridge-pi.stderr.log。
只取当前问题相关片段；输出前避免泄露 stderr 中潜在的凭证、任务正文或私密文件内容。
一次只改一个关键因素，再做能验证该假设的最小测试。

## 历史工具边界

rpc-client.py、rpc-send.sh、checkpoint-6.sh 和 term + tmux 是历史维护入口，
不属于日常降级路线；主流程故障先按上表定位。确需维护时先读相应脚本。
tmux send-keys -l 发送内容与 Enter 必须分开；不要将 pi stderr 合并进 RPC stdout。
