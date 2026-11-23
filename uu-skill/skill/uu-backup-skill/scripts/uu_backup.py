#!/usr/bin/env python3
"""在 sun-main 管理 UU 备份检查、按机方案和一次性修复。"""
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import uuid

HOME = Path.home()
ROOT = HOME / ".agent-backup/uu-backup-runs"
TARGETS = {"sun-work": ("en-air", "sunjingjun的MacBook Air"),
           "sun-home": ("zh-air", "孙京君的MacBook Air"),
           "sun-team": (None, "work的iMac")}
PROBE = Path(__file__).with_name("probe.py")
TRIGGER = "执行uu-backup"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def begin(message):
    require(message.strip() == TRIGGER, "仅接受用户单独发送的启动口令")
    cp = load(HOME / ".agent-backup/checkpoint.sun-main.json")
    require(cp.get("machine_id") == "sun-main", "请在 sun-main 控制端启动")
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    rid = dt.datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:10]
    work = ROOT / rid
    work.mkdir(mode=0o700)
    save(work / "start.json", {"run": rid, "targets": list(TARGETS)})
    return rid


def audit_cmd(machine, rid):
    return shlex.join(["python3", "-B", "-c", PROBE.read_text(), machine, rid])


def rpc(work, machine, command, stage):
    alias, name = TARGETS[machine]
    require(alias, "此目标使用 UU 现有终端，参照映射关系")
    cfg = HOME / ".config/uu-bridge/targets.json"
    cfg_data = load(cfg)
    entry = cfg_data["targets"][alias]
    require(cfg_data["self"] == "controller" and cfg_data["version"] == 1
            and entry["device_name"] == name and entry["host"] == "127.0.0.1"
            and bool(entry["device_id"]), "UU 路由身份有差异，先只读核对")
    prefix = work / (machine + "." + stage)
    # O_EXCL 防止并发、崩溃或无 ACK 时重复派发。
    save(Path(str(prefix) + ".dispatch.json"), {"target": alias, "port": entry["port"]})
    prompt = ("在当前目标终端原样运行下面这一条命令一次。仅返回命令最终输出的 JSON。"
              "遇到错误停止，不修改命令，不做其他操作。\n" + command)
    env = dict(os.environ, UU_TARGETS_FILE=str(cfg))
    proc = subprocess.run([sys.executable, str(HOME / ".local/bin/uu-task.py"),
                           "--target", alias, "--json", "--timeout", "480", prompt],
                          env=env, capture_output=True, text=True)
    receipt = json.loads(proc.stdout or "{}")
    meta = {k: receipt.get(k) for k in ("request_id", "status", "phase", "terminal_event")}
    meta["exit"] = proc.returncode
    save(Path(str(prefix) + ".transport.json"), meta)
    require(proc.returncode == 0 and receipt.get("status") == "success"
            and receipt.get("request_id") and receipt.get("phase") == "completed"
            and receipt.get("terminal_event") in ("agent_end", "agent_settled")
            and (receipt.get("target"), receipt.get("target_device_id"), receipt.get("port"),
                 receipt.get("host")) == (alias, entry["device_id"], entry["port"], entry["host"]),
            "派发未获一致终态，查看 transport.json；状态未知时禁止重发")
    return json.loads(receipt["result"])


def take_probe(work, machine, data):
    require(data.get("run") == work.name and data.get("machine") == machine
            and data.get("hostname") and data.get("user"), "回执与本轮目标不匹配")
    save(work / (machine + ".probe.json"), data)


def prepare(work, machine, source):
    report = load(work / "report.json")
    require(report[machine]["status"] == "异常", "仅对已确认异常的机器制定写入方案")
    evidence = load(work / (machine + ".probe.json"))
    require(evidence.get("identity") in ("checkpoint_matched", "checkpoint_missing")
            and (evidence.get("set_id") or evidence["identity"] == "checkpoint_missing"),
            "需要已确认的目标身份与基线")
    plan = load(source)
    fields = ("finding", "scope", "steps", "rollback", "verify", "script")
    require(not (work / (machine + ".approved.json")).exists(), "本轮已发批准，需先核实现有回执")
    require(set(plan) == set(fields) and all(isinstance(plan[k], str) and plan[k].strip()
            for k in fields), "方案需包含 finding/scope/steps/rollback/verify/script")
    subprocess.run(["/bin/bash", "-n"], input=plan["script"], text=True, check=True)
    item = {"run": work.name, "machine": machine, "hostname": evidence["hostname"],
            "user": evidence["user"], "set_id": evidence.get("set_id") or "", "plan": plan,
            "report_sha256": digest(report)}
    sha = digest(item)
    save(work / (machine + "." + sha + ".plan.json"), item)
    current = work / (machine + ".current")
    tmp = current.with_suffix(".current.tmp")
    tmp.write_text(sha)
    tmp.replace(current)
    return sha


def repair_cmd(work, machine, sha, reply):
    require(re.fullmatch(r"[0-9a-f]{64}", sha), "方案摘要无效")
    require((work / (machine + ".current")).read_text() == sha, "方案已换版")
    item = load(work / (machine + "." + sha + ".plan.json"))
    require(sha == digest(item) and item["run"] == work.name and item["machine"] == machine
            and digest(load(work / "report.json")) == item["report_sha256"], "方案或证据已变动")
    response = reply.strip().rstrip("。！!")
    only_one = len(list(work.glob("*.current"))) == 1
    require(response in ("批准修复 " + machine + " " + sha[:12], "批准修复 " + machine)
            or (only_one and response in ("批准", "同意执行修复方案", "批准执行修复方案")),
            "批准语句与本机本版方案不匹配")
    code = """import getpass,json,pathlib,platform,subprocess,sys
machine,host,user,sid,rid,sha,script=sys.argv[1:]
p=pathlib.Path.home()/'.agent-backup'/('checkpoint.'+machine+'.json')
cp=json.loads(p.read_text()) if p.exists() else {'machine_id':machine,'set_id':''}
if (cp.get('machine_id'),cp.get('set_id'),platform.node(),getpass.getuser()) != (machine,sid,host,user):
    raise SystemExit('目标身份或封存基线已变化，停止修复')
d=pathlib.Path.home()/'.agent-backup'/'uu-backup-repairs'/rid
d.mkdir(parents=True,exist_ok=True,mode=0o700)
with (d/(machine+'.started')).open('x') as f:
    f.write(sha)
with (d/(machine+'.log')).open('x') as log:
    rc=subprocess.run(['/bin/bash','-eu','-o','pipefail','-c',script],stdout=log,stderr=subprocess.STDOUT).returncode
r=dict(run=rid,machine=machine,plan=sha,exit=rc)
(d/(machine+'.result.json')).write_text(json.dumps(r))
print(json.dumps(r))"""
    return shlex.join(["env", "python3", "-B", "-c", "import os; os.umask(0o077)\n" + code,
                       machine, item["hostname"], item["user"], item["set_id"], work.name,
                       sha, item["plan"]["script"]])


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("start").add_argument("message")
    for action in ("probe", "import-probe", "report", "plan", "repair"):
        sub = commands.add_parser(action)
        sub.add_argument("run")
        if action != "report":
            sub.add_argument("machine", choices=TARGETS)
        if action in ("import-probe", "report", "plan"):
            sub.add_argument("file", type=Path)
        if action in ("probe", "repair"):
            sub.add_argument("--terminal", action="store_true", help="输出交给已核对 UU 终端的命令")
        if action == "repair":
            sub.add_argument("sha")
            sub.add_argument("--user-reply", required=True)
    a = parser.parse_args()
    if a.action == "start":
        print(begin(a.message))
        return
    require(re.fullmatch(r"[0-9]{8}T[0-9]{6}-[a-f0-9]{10}", a.run), "run 无效")
    work = ROOT / a.run
    require(load(work / "start.json")["run"] == a.run, "运行记录不匹配")
    with (work / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        run_action(a, work)


def run_action(a, work):
    if a.action == "report":
        report = load(a.file)
        require(set(report) == set(TARGETS), "三台机器都需要结论")
        for machine, row in report.items():
            require(row["status"] in ("通过", "异常", "未验证") and all(isinstance(row.get(k), str)
                    and row[k].strip() for k in ("agent", "doc_local", "doc_remote", "schedule", "evidence")),
                    "报告需逐项附核验结论与证据")
            if row["status"] == "通过":
                remote = load(work / (machine + ".github.json"))
                require(remote["agent"]["status"] == "verified"
                        and remote["doc"]["status"] in ("verified", "machine_archive_absent"),
                        "远端证据不完整；须先补证或列为未验证")
                e = load(work / (machine + ".probe.json"))
                require(e["identity"] == "checkpoint_matched" and e.get("set_id") == remote["agent"].get("set_id")
                        and e.get("set_id"), "机器身份或远端集合未匹配")
        save(work / "report.json", report)
    elif a.action == "plan":
        print(prepare(work, a.machine, a.file))
    elif a.action == "import-probe":
        take_probe(work, a.machine, load(a.file))
    elif a.action == "probe":
        cmd = audit_cmd(a.machine, a.run)
        if a.terminal:
            print(cmd)
        else:
            take_probe(work, a.machine, rpc(work, a.machine, cmd, "probe"))
    else:
        cmd = repair_cmd(work, a.machine, a.sha, a.user_reply)
        if not a.terminal:
            require(TARGETS[a.machine][0], "此机器使用 --terminal")
        approved = work / (a.machine + ".approved.json")
        if approved.exists():
            old = load(approved)
            transport = load(work / (a.machine + ".repair.transport.json"))
            require(a.terminal and old["channel"] == "rpc" and old["sha"] == a.sha
                    and transport.get("exit") == 3, "已有派发记录，请回读目标端，禁止重发")
            save(work / (a.machine + ".terminal-resume.json"), {"sha": a.sha})
        else:
            save(approved, {"run": a.run, "sha": a.sha, "reply": a.user_reply,
                            "channel": "terminal" if a.terminal else "rpc"})
        if a.terminal:
            print(cmd)
        else:
            result = rpc(work, a.machine, cmd, "repair")
            require(result.get("machine") == a.machine and result.get("plan") == a.sha
                    and result.get("run") == a.run and type(result.get("exit")) is int, "回执不匹配")
            save(work / (a.machine + ".result.json"), result)
            require(result["exit"] == 0, "修复返回非零，请在目标机回读日志并核对影响")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, OSError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit("uu-backup: " + str(exc))
