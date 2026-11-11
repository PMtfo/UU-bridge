# 用 UU 原生终端做跨机只读核验

2026-11-11 · 案例为三台 Mac 的 `agent-backup-skill` 轮询守卫复核。

当要查的是远端机器上的 Git 版本、launchd 服务和本地文件，用现成的 UU 原生终端可以直接取证。已配置的 UU-bridge pi RPC 仍适合委托 Agent 执行任务。两条通道各自验收：原生终端看目标 shell 回显，pi RPC 看本次 `get_state`、任务终止事件和业务结果。诊断 pi RPC 参见 [操作与排障](operations.md)。

## 现场操作

1. 在 UU 客户端选目标设备，优先复用对应的终端会话。先回读 `hostname`，并核对它与预期目标的对应关系。会话名称可能沿用旧名字。
2. 按机确认实际 skill 目录、业务目录和 LaunchAgent 标签，再发送一段输出精简的只读命令。多个目标的会话分别执行，逐台核对远端输出。把日期、主机、关键结果和证据来源放在同一条记录里。
3. 旧终端断开时，先看设备状态和其他会话，再尝试创建该目标的新终端。若返回 `open_timeout`，记录「本轮未刷新」，保留上一次成功回读的时间与结果，继续核验可达的机器。收到服务端连接提示时，已有会话和新建会话也分别验证。本次已有的两条会话仍可用，第三台的新会话未能打开。
4. 若断开发生在远端命令提交之后，先回读目标侧状态或日志，确认上一次动作的结果。涉及修改的命令尤其要先查回执，再决定是否补做。只读核验可以在会话恢复后重跑。

## 示例：回读轮询守卫与七仓

在已核对身份的目标终端运行。先把两个目录改为该机实际路径，示例使用默认主题库根目录。不同机器的 skill 安装目录和主题库根目录可能不同。

```bash
skill="$HOME/.agents/skills/agent-backup-skill"
topic_root="$HOME/Documents/Agent-Topics"

date '+%Y-%m-%d %H:%M:%S %z'
hostname
git -C "$skill" log -1 --format='skill %h %s'
grep -c '【守卫 [1-4]' "$skill/scripts/agent_backup.py"

if job=$(launchctl print "gui/$(id -u)/com.sun.topic-guard" 2>&1); then
  printf '%s\n' "$job" | awk '/runs =|last exit code =|run interval =/ { print }'
else
  printf 'launchctl print failed: %s\n' "$job"
fi

for topic in ad data material report livestream business coding; do
  repo="$topic_root/$topic"
  if status=$(git --no-optional-locks -C "$repo" status --porcelain=v1 --branch 2>&1); then
    printf '%-12s %s\n' "$topic" "$(printf '%s\n' "$status" | head -1)"
    if printf '%s\n' "$status" | grep -qv '^## '; then
      printf '  工作树有改动\n'
    fi
  else
    printf '%-12s %s\n' "$topic" "$status"
  fi
done
```

Git 状态与该机已缓存的 upstream 比较。需要核对实时远端时，再用 `git ls-remote` 读取远端引用并比对 SHA。launchd 运行次数和最近退出码描述的是历史执行，判断最近是否仍在巡检时，还要看带时间的守卫日志。把版本和运行证据贴回时，通常只需机器别名、时间、SHA、退出码和仓库摘要。

## 本次结论的写法

| 目标 | 本轮结果 | 可下的结论 |
|---|---|---|
| Mac A、Mac B | 在各自的 UU 原生终端取得新输出。skill 为 `8cf8847`，四层守卫均在，600 秒轮询，最近退出 `0`，七仓跟踪分支对齐 | 这两台的当前部署、近期运行和本地仓库状态已核验 |
| Mac C | 旧终端断开，新会话返回 `open_timeout`。此前曾读到同版本、守卫退出 `0` 和七仓对齐 | 保留历史证据，当前状态待刷新。超时只定位到本轮 UU 原生终端无法打开 |

这次现场验收覆盖版本、运行和对齐。要证明某个异常已经自动修复、企微已接收告警或 pi RPC 已恢复，分别回读对应的自愈记录、发送回执或 RPC 请求结果。
