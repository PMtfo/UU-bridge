"""本地夹具；不连接 UU 或真实 GitHub。"""
import contextlib
import getpass
import hashlib
import io
import json
import os
import platform
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import probe
import readback
import uu_backup as u


class Workflow(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        self.use(patch.object(u, "HOME", self.home))
        self.use(patch.object(u, "ROOT", self.home / "runs"))
        cp = self.home / ".agent-backup"
        cp.mkdir()
        u.save(cp / "checkpoint.sun-main.json", {"machine_id": "sun-main"})
        self.rid = u.begin(u.TRIGGER)
        self.work = u.ROOT / self.rid
        self.machine = "sun-team"
        self.data = dict(run=self.rid, machine=self.machine, hostname=platform.node(),
                         user=getpass.getuser(), set_id="set-a", identity="checkpoint_matched")
        self.cp = cp / "checkpoint.sun-team.json"
        u.save(self.cp, {"machine_id": self.machine, "set_id": "set-a"})
        self.plan = self.home / "plan.json"
        u.save(self.plan, {k: ("true" if k == "script" else "fixture") for k in
                           ("finding", "scope", "steps", "rollback", "verify", "script")})

    def use(self, p):
        self.addCleanup(p.stop)
        return p.start()

    def plan_for(self, machine="sun-team"):
        u.take_probe(self.work, machine, dict(self.data, machine=machine))
        if not (self.work / "report.json").exists():
            u.save(self.work / "report.json", {m: {"status": "异常"} for m in u.TARGETS})
        return u.prepare(self.work, machine, self.plan)

    def command(self, *argv):
        with patch.object(sys, "argv", ["uu_backup", *argv]), contextlib.redirect_stdout(io.StringIO()) as out:
            u.main()
        return out.getvalue()

    def test_trigger_and_missing_approval(self):
        for msg in ("请检查备份", "执行uu-backup吗", "不要执行uu-backup", "把执行uu-backup写成skill"):
            with self.assertRaises(ValueError):
                u.begin(msg)
        sha = self.plan_for()
        for reply in ("", "授权两台机器归档", "执行uu-backup", "批准修复 sun-home"):
            with self.assertRaises(ValueError):
                u.repair_cmd(self.work, self.machine, sha, reply)
        self.assertFalse((self.work / "sun-team.approved.json").exists())

    def test_new_version_and_replay(self):
        sha = self.plan_for()
        data = u.load(self.plan)
        data["steps"] = "changed"
        self.plan.write_text(json.dumps(data))
        new = u.prepare(self.work, self.machine, self.plan)
        with self.assertRaises(ValueError):
            u.repair_cmd(self.work, self.machine, sha, "批准")
        self.command("repair", self.rid, self.machine, new, "--user-reply", "批准", "--terminal")
        with self.assertRaises((ValueError, OSError)):
            self.command("repair", self.rid, self.machine, new, "--user-reply", "批准", "--terminal")

    def test_multi_host_approval(self):
        sha = self.plan_for()
        self.plan_for("sun-work")
        with self.assertRaises(ValueError):
            u.repair_cmd(self.work, self.machine, sha, "批准")
        self.assertTrue(u.repair_cmd(self.work, self.machine, sha, "批准修复 sun-team"))

    def test_target_guard_and_once(self):
        sha = self.plan_for()
        argv = shlex.split(u.repair_cmd(self.work, self.machine, sha, "批准"))
        i = argv.index("-c")
        def target():
            with patch.object(sys, "argv", ["python", *argv[i+2:]]), patch.object(Path, "home", return_value=self.home):
                with contextlib.redirect_stdout(io.StringIO()) as capture:
                    exec(compile(argv[i+1], "fixture-target", "exec"), {})
                return json.loads(capture.getvalue())
        self.cp.write_text(json.dumps({"machine_id": "sun-home", "set_id": "set-a"}))
        with self.assertRaises(SystemExit):
            target()
        self.assertFalse((self.home / ".agent-backup/uu-backup-repairs").exists())
        self.cp.write_text(json.dumps({"machine_id": self.machine, "set_id": "set-a"}))
        self.assertEqual(target()["exit"], 0)
        with self.assertRaises(FileExistsError):
            target()

    def test_rpc_unknown_and_terminal_route(self):
        with self.assertRaises(ValueError):
            u.rpc(self.work, self.machine, "true", "probe")
        cfg = self.home / ".config/uu-bridge"
        cfg.mkdir(parents=True)
        u.save(cfg / "targets.json", {"self": "controller", "version": 1, "targets": {"en-air":
            {"device_id": "fixture", "port": 17002, "host": "127.0.0.1", "device_name": u.TARGETS["sun-work"][1]}}})
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 5, '{"request_id":"fixture"}')) as send:
            with self.assertRaises(ValueError):
                u.rpc(self.work, "sun-work", "true", "probe")
            with self.assertRaises(FileExistsError):
                u.rpc(self.work, "sun-work", "true", "probe")
            self.assertEqual(send.call_count, 1)

    def test_report_and_isolated_doc(self):
        bad = self.home / "incomplete.json"
        u.save(bad, {self.machine: self.data})
        with self.assertRaises(ValueError):
            self.command("report", self.rid, str(bad))
        root = self.home / "Documents/Agent-Doc-Backup/essential/2020-01-01"
        root.mkdir(parents=True)
        (root / "a").write_bytes(b"ok")
        u.save(root / "manifest.json", {"entries": [{"destination": "a", "bytes": 2,
            "destination_sha256": hashlib.sha256(b"ok").hexdigest()}], "generated_at": "2020-01-01",
            "totals": {"files": 1, "bytes": 2}})
        self.assertEqual(probe.local_doc(self.home, self.machine)["status"], "registered_payload_matched")
        (root / "a").write_bytes(b"no")
        self.assertEqual(probe.local_doc(self.home, self.machine)["status"], "failed")

    def test_four_ledgers_and_eighteen_refs(self):
        machine, sid = "sun-team", "set-b"
        targets = {r + "/" + b: {"commit": b, "tree": "tree-" + b}
                   for r, branches in readback.REPOS.items() for b in branches}
        shared = {"machine_id": machine, "set_id": sid, "target_refs": targets}
        book = {"status": "completed", "set_id": sid, "shared": shared}
        def api(repo, path):
            if path.startswith("git/ref/"):
                return {"object": {"sha": "current-head"}}
            if path.startswith("git/matching-refs/"):
                prefix = path[len("git/matching-refs/"):]
                return [{"ref": "refs/" + prefix + b, "object": {"sha": b}}
                        for b in (*readback.REPOS[repo], "main")]
            return {"tree": {"sha": "tree-" + path.rsplit("/", 1)[1]}}
        with patch.object(readback, "api", side_effect=api), patch.object(readback, "ledger", return_value=book):
            result = readback.check_agent(machine, sid)
            self.assertEqual(result["status"], "verified")
            self.assertEqual(sum(len(x["refs"]) for x in result["repositories"].values()), 18)
            targets["Agent-secret/ssh"]["tree"] = "wrong"
            self.assertEqual(readback.check_agent(machine, sid)["status"], "mismatch")

    def test_pinned_doc_offline_git(self):
        repo = self.home / "fixture.git"
        subprocess.run(["git", "init", "--bare", "-q", repo], check=True)
        subprocess.run(["git", "-C", repo, "config", "uploadpack.allowFilter", "true"], check=True)
        run = "20200101T000000-sun-team"
        base = "backups/sun-team/" + run + "/"
        fp = hashlib.sha256(b"a\0" + hashlib.sha256(b"ok").hexdigest().encode()).hexdigest()
        manifest = json.dumps(dict(machine=self.machine, run_id=run, content_hash=fp, file_count=1, total_bytes=2)).encode()
        stream = b"commit refs/heads/main\ncommitter Fixture <fixture@example.invalid> 1000000000 +0000\ndata 1\nx\n"
        for key, data in (("manifest.json", manifest), ("CURRENT/a", b"ok")):
            stream += ("M 100644 inline " + base + key + "\ndata " + str(len(data)) + "\n").encode()+data+b"\n"
        subprocess.run(["git", "-C", repo, "fast-import", "--quiet"], input=stream+b"\ndone\n", check=True)
        with patch.dict(os.environ, {"GIT_CONFIG_COUNT":"1", "GIT_CONFIG_KEY_0":"url."+repo.as_uri()+".insteadOf",
            "GIT_CONFIG_VALUE_0":"https://github.com/PMtfo/doc-backup-skill.git","GIT_ALLOW_PROTOCOL":"file",
            "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":os.devnull}):
            self.assertEqual(readback.doc(self.machine)["status"], "verified")
            self.assertEqual(readback.doc("sun-home")["status"], "machine_archive_absent")


if __name__ == "__main__":
    unittest.main()
