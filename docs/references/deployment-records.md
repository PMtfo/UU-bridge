# UU-bridge 现场记录与本轮复盘

> 2026-09-12 更新 / writer=Codex：最新进度与经验见 [四机互联阶段复盘](retrospective-20260912.md)。
> 后续对话已记录三台 bridge 完成多目标版本安装；六条远端互调映射与九方向验收仍未完成。
> 以下保留 2026-09-10 早期单目标部署快照，文中的“本轮”“仍是 2.0.2”仅指当时阶段，不能作为当前部署结论。

writer=Codex；记录日期：2026-09-10。下述现场结果来自本对话已执行的命令和 receipt，
是历史证据，不是当前在线保证。本次流程优化没有重新连接目标或调用模型。

## 部署记录

- 目标：孙京君的MacBook Air；UU device ID aeawuejj2iaznrk6；目标用户 sunjingjun，hostname sunjingjundeMacBook-Air.local。
- 运行版本：2.0.2-sync-reliable；已部署代码 commit ed3b9eb384c9b8cf0e17064821f4042196a2ab84。
- 后续文档备份 commit：9598463f0d8f7ba887142677e4b232ae17d5e514。它是文档变更，不是新部署版本；不要称历史 commit 为“当前 main”。
- Python /opt/homebrew/bin/python3；Node /opt/homebrew/bin/node；pi /Users/sunjingjun/local/bin/pi。
- 服务 gui/501/com.uu.pi-bridge；监听 127.0.0.1:7007；live /Users/sunjingjun/pi-bridge.py。
- live SHA-256：4af8e98565a358b6f2094e5c903e87a099e98aaff5b616426acec54e45d4c5c9。
- 备份：/Users/sunjingjun/.local/state/uu-bridge/backups/20260910-004628。
- UU 映射 pi-bridge：本地 7007 → 此目标的 127.0.0.1:7007，已回读保存/开关/成功状态。
- 该目标文件传输当时不支持，因此从已确认 GitHub commit 在目标构建 manifest 包。
- Mac A receipt 根目录：~/Desktop/Hermes/scripts/uu-pi-remote/dist/receipts/。

| 证据 | 当时结果 |
|---|---|
| prepare-20260910-010218-1ba29d40.json | 17/17 本地测试，约 13.2 秒 |
| 安装器输出 | manifest 通过；staged/live GET_STATE_OK；INSTALLED |
| accept-20260910-005032-e5d05875.json | 3/3 精确标记、agent_end、退出 0；合计约 20.1 秒 |
| 重启后检查 | --check success/rpc_ready，退出 0，约 2.04 秒 |
| 最后一次检查 | 请求 uu-15c62ae7e2374efbb8e25638a640f90a；退出 0，约 2.01 秒 |
| 专项 UU 重连、睡眠/唤醒、关闭全部连接 | 本目标未验证 |

旧 lizhaohui 的 Mac mini / a1 属于另一目标，不能沿用它的用户、PID、验收或备份。
上次回复中的约 3 小时 42 分是工具记录的跨轮目标累计时间，不代表一次安装或本次文档更新耗时。
模型/网络响应时间取决于现场条件，上述秒数仅为观测。

## 可复用教训

| 观察到的问题 | 本次落实的规则 |
|---|---|
| 已有准备缓存，却在文档收尾再次 prepare --force | 按改动范围验证；文档不跑全量代码测试，代码优先正常 prepare |
| 已通过 full，继续 quick/多个重复 check | 为每阶段指定唯一完成依据，满足即推进下一阶段 |
| GUI 输入被当成上传成功，失焦/剪贴板覆盖后继续执行 | 目标窗口、命令结果、文件字节/commit 三层回读；仅短命令，串行操作 |
| 不支持文件传输仍容易陷入重复尝试 | 已知能力决定首选渠道；明确不支持即切换，未知路径两次/五分钟止损 |
| 老模板默认 a1、pi 路径，未区分新机器 | 设备 ID + 用户 + 真实路径现场确认；安装器动态解析仍保留 |
| 安装探针 10 秒遇到 pi 冷启动失败 | 安装探针已改 30 秒；按阶段定位，不把超时全部归因为桥接 bug |
| 新版本能 GUI 保存，skill 仍写“只能手动” | 工具/版本相关经验带范围；当前 schema 和现场状态优先 |
| skill 一处要求日常先 check，另一处禁止重复 check | 场景表是唯一入口；任务内置同会话 get_state |
| 已宣告完成，才发现仓库 docs 仍是旧版 | 文档源/副本/仓库一致性纳入完成前门禁 |
| 历史 main commit、现场状态散落多份文档 | 运行版本与流程版本分开；历史记录下沉；README 链接真源 |
| 最后阶段继续探索、扩大验收与清理范围 | 只处理明确成功标准；未测专项如实记录，必要工作完成后结束 |

## 本次变更范围

流程文档 2.0.2 → 2.1.0-workflow；本轮新增运行包 2.1.0-multitarget，旧目标服务仍是 2.0.2-sync-reliable。
未新增队列、自动重发、多机调度、远端守护服务或新的 RPC 实现。
本次不把历史终端收尾 tcp_write_error 认定为已修复问题。
