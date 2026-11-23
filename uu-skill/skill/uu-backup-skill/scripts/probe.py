"""UU 目标端只读探针。独立运行，stdout 只输出允许的元数据。"""
import datetime as dt
import getpass
import hashlib
import json
from pathlib import Path
import platform
import re
import sys


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def local_doc(home, machine):
    base = home / "Documents"
    if machine == "sun-team":
        root, pattern = base / "Agent-Doc-Backup/essential", r"\d{4}-\d{2}-\d{2}"
    else:
        root, pattern = base / "Backups", r"codex-essential-\d{8}"
    today = dt.date.today().strftime("%Y%m%d")
    candidates = [p for p in root.glob("*") if re.fullmatch(pattern, p.name)
                  and p.name.replace("codex-essential-", "").replace("-", "") <= today]
    folder = max(candidates, key=lambda p: p.name, default=None)
    if folder is None:
        return {"status": "unknown", "reason": "configured_output_needs_lookup"}
    result = {"path": str(folder), "status": "failed"}
    if folder.is_symlink() or not (folder / "manifest.json").is_file():
        return result
    manifest = load(folder / "manifest.json")
    total = 0
    seen = set()
    entries = manifest["entries"]
    for item in entries:
        relative = Path(item["destination"])
        dest = folder / relative
        if (relative.is_absolute() or ".." in relative.parts or dest.resolve() != dest
                or dest in seen or not dest.is_file()):
            return result
        seen.add(dest)
        h = hashlib.sha256()
        with dest.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                h.update(chunk)
        size = dest.stat().st_size
        if h.hexdigest() != item["destination_sha256"] or size != item["bytes"]:
            return result
        total += size
    expected = manifest["totals"]
    if entries and expected["files"] == len(entries) and expected["bytes"] == total:
        result.update(status="registered_payload_matched", files=len(entries), bytes=total,
                      generated_at=manifest["generated_at"], pending=manifest.get("pending_total"))
    return result


def collect(machine, run):
    home = Path.home()
    base = home / ".agent-backup"
    cp = base / ("checkpoint." + machine + ".json")
    result = dict(run=run, machine=machine, hostname=platform.node(), user=getpass.getuser(),
                  checked_at=dt.datetime.now(dt.timezone.utc).isoformat(), identity="unverified")
    if cp.is_file():
        checkpoint = load(cp)
        if checkpoint.get("machine_id") != machine:
            result["identity"] = "mismatch"
            return result
        result.update(identity="checkpoint_matched", checkpoint=str(cp),
                      set_id=checkpoint.get("set_id"), cutoff=checkpoint.get("window_until"),
                      sealed=checkpoint.get("completed_at"))
    else:
        result["identity"] = "checkpoint_missing"
        return result
    doctors = list(base.glob("governance-*/doctor.json"))
    doctors.extend((home / "Documents/Pi/tmp_exec/weekly-backup").glob("*/doctor.json"))
    for path in sorted(doctors, key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            doctor = load(path)
        except (ValueError, OSError):
            continue
        if doctor.get("set_id") and doctor["set_id"] == result["set_id"]:
            result.update(doctor_path=str(path), doctor_ok=doctor.get("ok"))
            break
    try:
        result["doc"] = local_doc(home, machine)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        result["doc"] = {"status": "unknown", "error_type": type(exc).__name__}
    result["scheduler_path_present"] = (home / ".pi/agent/scheduled-tasks.json").is_file()
    return result


if __name__ == "__main__":
    print(json.dumps(collect(*sys.argv[1:]), ensure_ascii=False))
