#!/usr/bin/env python3
"""仅从已知私库读取 Agent 账本、引用和 Doc 固定提交的实际载荷。"""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

REPOS = {"Agent-runtime": ("runtime-core", "runtime-adapter"),
         "Agent-capability": ("mcp-cli", "tool-plugin", "skill", "subagent", "cron"),
         "Agent-knowledge": ("ssot", "memory", "manifest", "session"),
         "Agent-secret": ("model", "key", "ssh")}


def api(repo, path, ref=None):
    args = ["gh", "api", "--method", "GET", "repos/PMtfo/" + repo + "/" + path]
    if ref:
        args += ["-f", "ref=" + ref]
    return json.loads(subprocess.check_output(args, stderr=subprocess.PIPE, timeout=45))


def ledger(repo, sid, ref):
    obj = api(repo, "contents/backup-sets/" + sid + "/backup-set.json", ref)
    return json.loads(base64.b64decode(obj["content"]))


def check_agent(machine, sid):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", sid):
        raise ValueError("set_id 无效")
    result = {}
    common = None
    for repo, branches in REPOS.items():
        head = api(repo, "git/ref/heads/main")["object"]["sha"]
        book = ledger(repo, sid, head)
        prefix = "heads/snapshots/" + machine + "/" + sid + "/"
        refs = {v["ref"][len("refs/" + prefix):]: v["object"]["sha"]
                for v in api(repo, "git/matching-refs/" + prefix)}
        shared = book["shared"]
        good = (book.get("status") == "completed" and book.get("set_id") == sid
                and shared.get("machine_id") == machine and shared.get("set_id") == sid
                and (common is None or common == shared) and set(refs) == set(branches) | {"main"}
                and ledger(repo, sid, refs["main"]) == book)
        common = shared
        trees = {}
        for branch, commit in refs.items():
            tree = api(repo, "git/commits/" + commit)["tree"]["sha"]
            trees[branch] = tree
            if branch in branches:
                expected = shared["target_refs"].get(repo + "/" + branch, {})
                good = good and expected.get("commit") == commit and expected.get("tree") == tree
        result[repo] = dict(head=head, refs=refs, trees=trees, ok=good)
    return dict(status="verified" if all(r["ok"] for r in result.values()) else "mismatch",
                set_id=sid, repositories=result)


def doc(machine):
    # 仅获取树和所选 CURRENT 的 blob；不 checkout 或执行仓库内的文件。
    with tempfile.TemporaryDirectory(prefix="uu-doc-") as tmp:
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        def git(*args):
            return subprocess.check_output(["git", "-C", tmp, *args], env=env,
                                           stderr=subprocess.PIPE, timeout=180)
        git("init", "-q")
        git("remote", "add", "origin", "https://github.com/PMtfo/doc-backup-skill.git")
        git("fetch", "-q", "--no-tags", "--depth=1", "--filter=blob:none", "origin", "refs/heads/main")
        head = git("rev-parse", "FETCH_HEAD").decode().strip()
        root = head + ":backups/" + machine
        if not git("ls-tree", head, "backups/" + machine):
            return dict(status="machine_archive_absent", head=head)
        runs = [p.decode() for p in git("ls-tree", "-z", "--name-only", root).split(b"\0")
                if p and re.fullmatch(rb"\d{4}[-0-9TZa-zA-Z_.]*", p)]
        if not runs:
            return dict(status="no_dated_run", head=head)
        run = max(runs, key=lambda s: (s.replace("-", "")[:8], s))
        base = root + "/" + run
        manifest = json.loads(git("show", base + "/manifest.json"))
        records = []
        for line in git("ls-tree", "-r", "-z", base + "/CURRENT").split(b"\0"):
            if not line:
                continue
            meta, path = line.split(b"\t", 1)
            mode, kind, oid = meta.split()
            if mode not in (b"100644", b"100755") or kind != b"blob":
                return dict(status="unexpected_object", head=head, run=run)
            records.append((Path(path.decode()), oid))
        total = 0
        entries = []
        for path, oid in sorted(records):
            data = git("cat-file", "blob", oid)
            total += len(data)
            entries.append(str(path).encode() + b"\0" + hashlib.sha256(data).hexdigest().encode())
        h = hashlib.sha256(b"\n".join(entries)).hexdigest()
        good = (bool(records) and manifest.get("machine") == machine and manifest.get("run_id") == run
                and (h, len(entries), total) == (manifest.get("content_hash"),
                     manifest.get("file_count"), manifest.get("total_bytes")))
        return dict(status="verified" if good else "mismatch", head=head, run=run,
                    hash=h, files=len(entries), bytes=total, generated_at=manifest.get("generated_at"))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("machine", choices=("sun-work", "sun-home", "sun-team"))
    p.add_argument("--set-id", help="取自目标 canonical checkpoint；缺失时仍回读 Doc")
    a = p.parse_args()
    out = {}
    for name in ("agent", "doc"):
        try:
            if name == "doc":
                out[name] = doc(a.machine)
            elif a.set_id:
                out[name] = check_agent(a.machine, a.set_id)
            else:
                out[name] = {"status": "set_id_unknown"}
        except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as exc:
            out[name] = {"status": "unverified", "error_type": type(exc).__name__}
            if isinstance(exc, subprocess.CalledProcessError):
                out[name]["code"] = exc.returncode
                err = (exc.stderr or b"").decode(errors="replace")
                out[name]["reason"] = next((s for s in ("HTTP 404", "HTTP 403", "HTTP 401",
                    "Could not resolve host", "Authentication failed") if s in err), "read_failed")
    print(json.dumps(out, ensure_ascii=False))
    return 0 if all(v["status"] == "verified" for v in out.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
