import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "school.sqlite3"
        self.command = [sys.executable, "-m", "online_school", "--db", str(self.database)]
        imported = self.cli("submit", "data/submissions.jsonl")
        self.assertEqual(imported, {"accepted": 3, "duplicate": 1, "errors": []})

    def cli(self, *args: str, expected: int = 0) -> dict:
        result = subprocess.run([*self.command, *args], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_submit_analyze_status_and_report_in_separate_processes(self) -> None:
        self.assertEqual(self.cli("submit", "data/submissions.jsonl")["duplicate"], 4)
        args = ("analyze", "sub-001", "--analyzer", "template", "--key", "first")
        saved = self.cli(*args)["jobs"][0]
        self.assertEqual(saved["status"], "succeeded")
        self.assertEqual(self.cli("status", saved["job_id"]), saved)
        self.assertEqual(self.cli("status", "--key", "first"), saved)
        self.assertEqual(self.cli(*args)["jobs"], [saved])
        report = self.cli("report", "--key", "first")
        self.assertEqual(report, self.cli("report", saved["job_id"]))
        self.assertEqual(report["config_hash"], saved["config_hash"])
        self.assertEqual(report["submission_id"], "sub-001")
        self.assertEqual([item["start_line"] for item in report["evidence"]], [1, 3])
        self.assertEqual(report["evidence"][1]["quote"], "numbers = [1, 2, 3]")

    def test_config_change_rejects_reused_key(self) -> None:
        args = ("analyze", "sub-001", "--analyzer", "template", "--key", "same")
        job = self.cli(*args)["jobs"][0]
        other = self.database.parent / "other.json"
        data = json.loads(Path("data/assignments.json").read_text(encoding="utf-8"))
        data[0]["template_code"] = "print(sum(numbers))"
        other.write_text(json.dumps(data), encoding="utf-8")
        failed = self.cli(*args, "--assignments", str(other), expected=1)
        self.assertEqual(failed["errors"][0]["code"], "conflict")
        self.assertEqual(self.cli("status", "--key", "same"), job)

    def test_batch_collects_errors_and_keeps_rejected_submission(self) -> None:
        result = self.cli("analyze", "sub-001", "unknown", "sub-002", "sub-003",
                          "--key", "a", "--key", "b", "--key", "c", "--key", "d",
                          "--queue-limit", "2", "--analyzer", "features", expected=1)
        self.assertEqual([job["status"] for job in result["jobs"]], ["succeeded", "succeeded"])
        self.assertEqual([error["code"] for error in result["errors"]], ["not_found", "queue_full"])
        accepted = self.cli("analyze", "sub-003", "--key", "d")["jobs"][0]
        self.assertEqual(accepted["attempt_no"], 1)

    def test_timeout_and_unknown_report(self) -> None:
        result = self.cli("analyze", "sub-001", "--key", "late", "--analyzer", "slow",
                          "--timeout", "0.02", "--delay", "10", expected=1)
        self.assertEqual(result["jobs"][0]["status"], "timed_out")
        self.assertEqual(self.cli("report", "--key", "late", expected=1)["code"], "invalid_state")
        self.assertEqual(self.cli("status", "missing", expected=1)["code"], "not_found")
        self.assertEqual(self.cli("report", "--key", "missing", expected=1)["code"], "not_found")

    def test_argument_errors(self) -> None:
        for args in (["--timeout", "nan"], ["--queue-limit", "0"], ["--key", "extra"]):
            result = subprocess.run([*self.command, "analyze", "sub-001", "--key", "bad", *args],
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 2)
        self.assertEqual(self.cli("status", "--key", "bad", expected=1)["code"], "not_found")

    @unittest.skipUnless(os.name == "posix", "проверка сигналов терминала POSIX")
    def test_ctrl_c_and_unexpected_shutdown(self) -> None:
        for key, stop, expected in (("normal", signal.SIGINT, "cancelled"),
                                    ("abrupt", signal.SIGTERM, "failed")):
            with self.subTest(key=key):
                command = [*self.command, "analyze", "sub-001", "--key", key, "--analyzer", "slow",
                           "--delay", "60", "--timeout", "90"]
                with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as batch:
                    try:
                        # ждём подтверждения из другой команды, а не произвольное время
                        for _ in range(30):
                            result = subprocess.run([*self.command, "status", "--key", key],
                                                    capture_output=True, text=True, timeout=5)
                            if result.returncode == 0 and json.loads(result.stdout)["status"] == "running":
                                break
                        else:
                            self.fail("Не удалось дождаться running.")
                        batch.send_signal(stop)
                        stdout, stderr = batch.communicate(timeout=5)
                    finally:
                        if batch.poll() is None:
                            batch.kill()
                    if stop == signal.SIGINT:
                        self.assertEqual(batch.returncode, 130, stderr)
                        self.assertEqual(json.loads(stdout)["jobs"][0]["status"], expected)
                saved = self.cli("status", "--key", key)
                self.assertEqual(saved["status"], expected)
                if stop == signal.SIGTERM:
                    self.assertEqual(saved["error"], "interrupted")
                self.assertEqual(self.cli("report", "--key", key, expected=1)["code"], "invalid_state")
