import json
import sqlite3
from contextlib import closing

from tests.cli_case import CliCase


class RecoveryTests(CliCase):
    def setUp(self) -> None:
        super().setUp()
        self.cli("submit", "data/submissions.jsonl")

    def test_real_crash_before_and_after_save(self) -> None:
        for point, expected_status, attempts in (("before-save", "running", 2), ("after-save", "awaiting_ack", 1)):
            with self.subTest(point=point):
                request = ("analyze", "sub-001", "--key", point, "--config", "config/demo.json")
                self.cli(*request, "--crash", point, expected=75)
                partial = self.cli("status", "--key", point)
                self.assertEqual(partial["status"], expected_status)
                with closing(sqlite3.connect(self.path)) as db:
                    before = db.execute("SELECT report_id FROM reports WHERE job_id=?", (partial["job_id"],)).fetchall()
                self.assertEqual(len(before), int(point == "after-save"))
                recovered, = self.cli("recover")["jobs"]
                self.assertEqual((recovered["status"], recovered["attempt_no"]), ("succeeded", attempts))
                self.assertEqual(recovered["job_id"], partial["job_id"])
                self.assertEqual(self.cli("recover")["jobs"], [])
                self.assertEqual(self.cli(*request)["jobs"], [recovered])
                saved = self.cli("report", "--key", point)
                with closing(sqlite3.connect(self.path)) as db:
                    rows = db.execute("SELECT report_id FROM reports WHERE job_id=?", (partial["job_id"],)).fetchall()
                self.assertEqual(rows, [(saved["report_id"],)])
                if before:
                    self.assertEqual(rows, before)
                events = [e for e in self.cli("diagnostics")["events"] if e["job_id"] == recovered["job_id"]]
                self.assertEqual(sum(e["status"] == "running" for e in events), attempts)
                self.assertEqual(sum(e["error_code"] == "interrupted" for e in events), attempts - 1)

    def test_crash_does_not_reset_retry_budget(self) -> None:
        config = self.path.with_name("policy.json")
        config.write_text('{"max_attempts":1}', encoding="utf-8")
        self.cli("analyze", "sub-001", "--key", "only", "--config", str(config), "--crash", "before-save",
                 expected=75)
        job, = self.cli("recover", expected=1)["jobs"]
        self.assertEqual((job["status"], job["error_code"], job["attempt_no"]), ("failed", "interrupted", 1))
        self.assertEqual(self.cli("recover")["jobs"], [])

    def test_faulty_plugin_isolated_and_logs_redacted(self) -> None:
        self.cli("submit", "data/failures.jsonl")
        ids = ["ok", "retry", "offline", "broken", "invalid"]
        keys = [part for key in ids for part in ("--key", "PRIVATE-KEY-" + key)]
        request = ["analyze", *["demo-" + name for name in ids], *keys, "--analyzer", "unstable",
                   "--config", "config/demo.json"]
        jobs = self.cli(*request, expected=1)["jobs"]
        self.assertEqual([(job["attempt_no"], job["status"], job["error_code"]) for job in jobs], [
            (1, "succeeded", None), (2, "succeeded", None), (3, "failed", "unavailable"),
            (1, "failed", "plugin_error"), (1, "failed", "invalid_code"),
        ])
        self.assertEqual(len({j["correlation_id"] for j in jobs}), 1)
        self.assertEqual(self.cli(*request, expected=1)["jobs"], jobs)
        diag = self.cli("diagnostics")
        self.assertEqual(diag["summary"]["statuses"], {"succeeded": 2, "failed": 3})
        self.assertEqual(diag["summary"]["retries"], 3)
        self.assertGreater(diag["summary"]["duration_ms"], 0)
        for event in diag["events"]:
            self.assertEqual(set(event), {"correlation_id", "job_id", "attempt_no", "status", "duration_ms",
                                          "error_code", "analyzer_version", "created_at"})
        for value in ("PRIVATE-KEY", "print(sum", "student-", "Внутренний сбой", "demo-offline"):
            self.assertNotIn(value, json.dumps(diag, ensure_ascii=False))

    def test_queue_conflict_and_cpu_plugin(self) -> None:
        result = self.cli("analyze", "sub-001", "sub-002", "--key", "a", "--key", "b",
                          "--queue-limit", "1", "--analyzer", "features", expected=1)
        self.assertEqual(result["errors"][0]["code"], "queue_full")
        self.assertEqual(result["jobs"][0]["status"], "succeeded")
        conflict = self.cli("analyze", "sub-002", "--key", "a", expected=1)
        self.assertEqual(conflict["errors"][0]["code"], "conflict")
        self.assertEqual(self.cli("analyze", "sub-002", "--key", "b")["jobs"][0]["attempt_no"], 1)

    def test_bad_schema_never_reaches_analyzer(self) -> None:
        path = self.path.with_name("invalid.jsonl")
        path.write_text('{"submission_id":"bad"}\n', encoding="utf-8")
        self.assertEqual(self.cli("submit", str(path), expected=1)["errors"][0]["code"], "schema_error")
        self.assertEqual(self.cli("diagnostics")["events"], [])
