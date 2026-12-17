#!/usr/bin/env python3
"""Local preparation / bounded acceptance; RPC remains exclusively in uu-task.py."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import plistlib
import signal
import subprocess
import sys
import tempfile
import tarfile
import time
import uuid

ROOT = Path(__file__).resolve().parent
CONFIG_FILES = tuple(
    sorted(f"configs/{path.name}" for path in (ROOT / "configs").glob("targets.*.json"))
)
RELEASE_FILES = (
    "VERSION", "pi-bridge.py", "com.uu.pi-bridge.plist.in", "install-remote.sh",
    "install-client.sh", "uu-task.py", "uu-flow.py", "configs/README.md",
) + CONFIG_FILES


def sha(data):
    return hashlib.sha256(data).hexdigest()


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def inputs(root):
    names = set(RELEASE_FILES) | {"build-package.sh"}
    names.update(p.relative_to(root).as_posix() for p in root.glob("test*.py"))
    names.update(p.relative_to(root).as_posix() for p in (root / "fixtures").rglob("*.py"))
    return {name: (root / name).read_bytes() for name in sorted(names)}


def fingerprint(files):
    identity = {"files": {name: sha(data) for name, data in files.items()},
                "python": sys.version, "executable": sys.executable,
                "platform": platform.platform(), "path": os.environ.get("PATH", "")}
    return sha(json.dumps(identity, sort_keys=True).encode())


def cached_package(path, digest):
    try:
        value = json.loads(path.read_text())
        package = Path(value["package"])
        if (value["status"] == "success" and value["source_sha256"] == digest
                and isinstance(value["version"], str) and value["version"].strip()
                and sha(package.read_bytes()) == value["package_sha256"]):
            return value
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def verify_package(package, files):
    with tarfile.open(package, "r:gz") as archive:
        expected_names = set(RELEASE_FILES) | {"manifest.sha256"}
        names = archive.getnames()
        if set(names) != expected_names or len(names) != len(expected_names):
            raise ValueError("unexpected package members")
        for name in RELEASE_FILES:
            member = archive.getmember(name)
            if not member.isfile() or archive.extractfile(member).read() != files[name]:
                raise ValueError("package differs from tested source: " + name)
        expected = "".join(f"{sha(files[name])}  {name}\n" for name in RELEASE_FILES)
        manifest = archive.getmember("manifest.sha256")
        if not manifest.isfile() or archive.extractfile(manifest).read().decode() != expected:
            raise ValueError("package manifest mismatch")


def command(argv, cwd, budget):
    if budget <= 0:
        raise subprocess.TimeoutExpired(argv[0], budget)
    with subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, start_new_session=True) as proc:
        try:
            stdout, stderr = proc.communicate(timeout=budget)
            return subprocess.CompletedProcess(argv, proc.returncode, stdout, stderr)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                proc.communicate(timeout=0.5)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.communicate(timeout=0.5)
            raise


def prepare(args, report):
    files = inputs(ROOT)
    digest = fingerprint(files)
    cache = ROOT / "dist" / "receipts" / ("prepared-" + digest + ".json")
    hit = None if args.force else cached_package(cache, digest)
    if hit:
        report.update({key: hit[key] for key in ("source_sha256", "package", "package_sha256", "version")})
        report.update(status="success", cache_hit=True, tested_receipt=str(cache))
        return 0
    report.update(source_sha256=digest, cache_hit=False)
    deadline = time.monotonic() + args.budget
    # Test exactly the immutable bytes subsequently packaged, not a moving checkout.
    with tempfile.TemporaryDirectory(prefix="uu-flow-") as directory:
        stage = Path(directory)
        for name, data in files.items():
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            if name.endswith(".py"):
                compile(data, name, "exec")
        plistlib.loads(files["com.uu.pi-bridge.plist.in"])
        version = files["VERSION"].decode().strip()
        if not version or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-_" for c in version):
            raise ValueError("VERSION contains unsafe characters")
        report["version"] = version
        for name, argv in (
            ("shell_syntax", ["bash", "-n", "install-remote.sh"]),
            ("client_shell_syntax", ["bash", "-n", "install-client.sh"]),
            ("builder_syntax", ["bash", "-n", "build-package.sh"]),
            ("local_tests", [sys.executable, "-W", "error::ResourceWarning", "-m", "unittest", "discover", "-v"]),
        ):
            started = time.monotonic()
            result = command(argv, stage, deadline - started)
            report["steps"].append({"name": name, "exit_code": result.returncode,
                                    "elapsed_s": round(time.monotonic() - started, 3)})
            print(result.stdout + result.stderr, end="", file=sys.stderr)
            if result.returncode:
                return result.returncode
        package = ROOT / "dist" / f"uu-pi-remote-{version}-{digest[:12]}-{uuid.uuid4().hex[:8]}.tar.gz"
        built = command(["bash", "build-package.sh", str(package)], stage, deadline - time.monotonic())
        if built.returncode:
            print(built.stderr, file=sys.stderr)
            return built.returncode
        verify_package(package, files)
        report.update(status="success", package=str(package), package_sha256=sha(package.read_bytes()))
    save(cache, report)
    return 0


def accept(args, report):
    deadline = time.monotonic() + args.budget
    target = (getattr(args, "target", None) or "").strip() or None
    report["target"] = target
    # Each task already performs get_state in the same session. No duplicate check.
    for number in range(3 if args.full else 1):
        marker = "UU_SMOKE_" + uuid.uuid4().hex[:12]
        budget = deadline - time.monotonic()
        if budget <= 0:
            report["error"] = "acceptance_budget_exhausted_before_next_task"
            return 3
        argv = [sys.executable, str(ROOT / "uu-task.py")]
        if target is not None:
            argv.extend(["--target", target])
        argv.extend(["--json", "--timeout", str(budget),
                     "--connect-timeout", str(min(5, budget)), "--ready-timeout", str(min(10, budget)),
                     f"只回复 {marker}，不要调用工具，不要读写文件。"])
        started = time.monotonic()
        try:
            result = command(argv, ROOT, budget)
        except subprocess.TimeoutExpired:
            report["steps"].append({"name": f"smoke_{number + 1}", "exit_code": 5,
                                    "status": "unknown", "error": "client_deadline_exceeded"})
            report["status"] = "unknown"
            return 5  # Sending may have happened; never resend, even in full mode.
        step = {"name": f"smoke_{number + 1}", "exit_code": result.returncode,
                "elapsed_s": round(time.monotonic() - started, 3)}
        report["steps"].append(step)
        try:
            event = json.loads(result.stdout)
            step.update({key: event.get(key) for key in ("request_id", "phase", "status", "terminal_event")})
            step["error_category"] = (event.get("error") or {}).get("category")
            step["marker_match"] = event.get("result") == marker
            valid = (result.returncode == 0 and event.get("status") == "success"
                     and event.get("phase") == "completed" and event.get("terminal_event") == "agent_end"
                     and step["marker_match"])
        except (ValueError, AttributeError, TypeError):
            step["error_category"] = "invalid_client_report"
            valid = False
        if not valid:
            if result.returncode < 0 or result.returncode == 5:
                report["status"] = "unknown"
                return 5
            return result.returncode or 4
    report["status"] = "success"
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "accept"))
    parser.add_argument("--full", action="store_true", help="accept: three independent smoke tasks")
    parser.add_argument("--force", action="store_true", help="prepare: ignore the local test cache")
    parser.add_argument("--target", help="accept: 按 targets.json 中的别名选择目标")
    parser.add_argument("--budget", type=float, help="total seconds; prepare 60 / accept 30 / full 90")
    args = parser.parse_args()
    if args.full and args.action != "accept" or args.force and args.action != "prepare" or args.target and args.action != "accept":
        parser.error("--full/--target only support accept; --force only supports prepare")
    if args.budget is None:
        args.budget = 60 if args.action == "prepare" else (90 if args.full else 30)
    if not math.isfinite(args.budget) or args.budget <= 0:
        parser.error("--budget must be finite and positive")
    started = time.monotonic()
    report = {"action": args.action, "status": "failed", "steps": [], "budget_s": args.budget,
              "target": getattr(args, "target", None), "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    try:
        code = prepare(args, report) if args.action == "prepare" else accept(args, report)
    except KeyboardInterrupt:
        report.update(status="unknown" if args.action == "accept" else "failed", error="interrupted")
        code = 5 if args.action == "accept" else 130
    except (OSError, ValueError, SyntaxError, tarfile.TarError, subprocess.TimeoutExpired) as exc:
        report["error"] = type(exc).__name__ + ": " + str(exc)
        code = 2
    report.update(exit_code=code, elapsed_s=round(time.monotonic() - started, 3))
    receipt = ROOT / "dist" / "receipts" / f"{args.action}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}.json"
    save(receipt, report)
    report["receipt"] = str(receipt)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
