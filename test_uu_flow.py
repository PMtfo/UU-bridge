"""Fast workflow tests. Never connect to UU or invoke a real model."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("uu_flow", Path(__file__).with_name("uu-flow.py"))
flow = importlib.util.module_from_spec(spec)
spec.loader.exec_module(flow)


class WorkflowTests(unittest.TestCase):
    @unittest.skipUnless((flow.ROOT / "uu-skill").is_dir(), "standalone release staging")
    def test_installer_ships_current_client(self):
        for name in ("uu-flow.py", "uu-task.py"):
            with self.subTest(name=name):
                self.assertEqual((flow.ROOT / name).read_bytes(),
                                 (flow.ROOT / "uu-skill" / name).read_bytes())

    def test_fingerprint_changes_with_any_input(self):
        self.assertNotEqual(flow.fingerprint({"test.py": b"old"}), flow.fingerprint({"test.py": b"new"}))

    def test_builder_has_only_manifested_files_and_exact_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory) / "release.tar.gz"
            result = flow.command(["bash", "build-package.sh", str(package)], flow.ROOT, 3)
            self.assertEqual(result.returncode, 0, result.stderr)
            files = flow.inputs(flow.ROOT)
            flow.verify_package(package, files)
            files["pi-bridge.py"] = b"changed after testing"
            with self.assertRaisesRegex(ValueError, "differs"):
                flow.verify_package(package, files)

    def test_cache_requires_source_and_archive_match(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "test.tar.gz"
            archive.write_bytes(b"original")
            receipt = Path(directory) / "receipt.json"
            flow.save(receipt, {"package": str(archive), "package_sha256": flow.sha(b"original"),
                                "source_sha256": "source", "version": "1", "status": "success"})
            self.assertIsNotNone(flow.cached_package(receipt, "source"))
            self.assertIsNone(flow.cached_package(receipt, "changed"))
            archive.write_bytes(b"damaged")
            self.assertIsNone(flow.cached_package(receipt, "source"))

    def test_partial_receipt_is_a_cache_miss(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "test.tar.gz"
            archive.write_bytes(b"test")
            receipt = Path(directory) / "receipt.json"
            flow.save(receipt, {"package": str(archive), "package_sha256": flow.sha(b"test"),
                                "source_sha256": "source", "status": "success"})
            self.assertIsNone(flow.cached_package(receipt, "source"))

    def acceptance(self, side_effect, full=False):
        report = {"status": "failed", "steps": []}
        with patch.object(flow, "command", side_effect=side_effect) as invoke:
            code = flow.accept(argparse.Namespace(budget=1, full=full), report)
        return code, report, invoke.call_count

    @staticmethod
    def success(argv, cwd, budget):
        marker = argv[-1].split()[1].split("，")[0]
        return subprocess.CompletedProcess(argv, 0, json.dumps({"result": marker, "status": "success",
                    "phase": "completed", "terminal_event": "agent_end", "request_id": "test"}), "")

    def test_quick_one_request_full_three(self):
        self.assertEqual(self.acceptance(self.success)[::2], (0, 1))
        self.assertEqual(self.acceptance(self.success, full=True)[::2], (0, 3))

    def test_accept_passes_target(self):
        report = {"status": "failed", "steps": []}
        with patch.object(flow, "command", side_effect=self.success) as invoke:
            code = flow.accept(argparse.Namespace(budget=1, full=False, target="lz-mini"), report)
        self.assertEqual(code, 0)
        self.assertEqual(report["target"], "lz-mini")
        self.assertEqual(invoke.call_args.args[0][2:4], ["--target", "lz-mini"])

    def test_unknown_stops_full_without_resend(self):
        result = subprocess.CompletedProcess([], 5, '{"status":"unknown","error":{"category":"eof"}}', "")
        code, report, calls = self.acceptance(lambda *a: result, full=True)
        self.assertEqual((code, report["status"], calls), (5, "unknown", 1))

    def test_hard_deadline_is_unknown_and_not_retried(self):
        code, report, calls = self.acceptance(subprocess.TimeoutExpired("client", 1), full=True)
        self.assertEqual((code, report["status"], calls), (5, "unknown", 1))

    def test_wrong_marker_or_invalid_report_fails_fast(self):
        for output in ('{"result":"wrong","status":"success"}', 'not json'):
            result = subprocess.CompletedProcess([], 0, output, "")
            self.assertEqual(self.acceptance(lambda *a: result, full=True)[::2], (4, 1))

    def test_failed_tests_do_not_build_or_cache(self):
        report = {"status": "failed", "steps": []}
        def reject_tests(argv, cwd, budget):
            return subprocess.CompletedProcess(argv, 1 if "unittest" in argv else 0, "", "")
        with patch.object(flow, "command", side_effect=reject_tests) as invoke, patch.object(flow, "save") as save:
            code = flow.prepare(argparse.Namespace(force=True, budget=2), report)
        self.assertEqual(code, 1)
        self.assertEqual(invoke.call_count, 4)
        save.assert_not_called()


if __name__ == "__main__":
    unittest.main()
