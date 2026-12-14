import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from online_school.journal import Journal
from online_school.parsing import validate_submission
from online_school.plugins import Plugin
from online_school.policy import RetryPolicy
from online_school.runner import Runner
from tests.helpers import assignment, submission_data


class TimeoutAnalyzer:
    def analyze(self, submission, context):
        raise TimeoutError("PRIVATE-SERVICE-DATA")


class BrokenAnalyzer:
    def analyze(self, submission, context):
        raise RuntimeError(submission.code)


class RunnerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Journal(Path(folder.name) / "test.sqlite3")
        self.addCleanup(self.store.close)
        submission = validate_submission(dict(submission_data(), code="value = 'PRIVATE-SOURCE'"))
        self.store.add(submission)
        self.job = self.store.enqueue(submission, assignment(), "test", "1",
                                      RetryPolicy(2, 0, 0), "PRIVATE-KEY", uuid4().hex)

    async def test_timeout_limit_and_no_sensitive_data(self) -> None:
        runner = Runner(self.store, plugins={"test": Plugin("1", TimeoutAnalyzer)})
        done, = await runner.run([self.job])
        self.assertEqual((done.status, done.attempt_no), ("timed_out", 2))
        self.assertNotIn("PRIVATE", json.dumps(self.store.diagnostics()))

    async def test_unexpected_error_is_not_retried_or_logged_verbatim(self) -> None:
        runner = Runner(self.store, plugins={"test": Plugin("1", BrokenAnalyzer)})
        done, = await runner.run([self.job])
        self.assertEqual((done.error_code, done.attempt_no), ("plugin_error", 1))
        self.assertNotIn("PRIVATE", json.dumps(self.store.diagnostics()))

    async def test_plugin_version_is_frozen_at_submission(self) -> None:
        runner = Runner(self.store, plugins={"test": Plugin("2", BrokenAnalyzer)})
        done, = await runner.run(self.store.pending())
        self.assertEqual((done.error_code, done.attempt_no), ("plugin_version", 1))

    async def test_report_write_error_has_a_finite_budget(self) -> None:
        from online_school.analyzers import LengthAnalyzer

        submission = self.store.get("sub-001")
        job = self.store.enqueue(submission, assignment(), "length", "1.0.0",
                                 RetryPolicy(2, 0, 0), "save-error", uuid4().hex)
        self.store.db.execute("""
            CREATE TRIGGER reject BEFORE INSERT ON reports BEGIN SELECT RAISE(ABORT, 'fail'); END
        """)
        runner = Runner(self.store, plugins={"length": Plugin("1.0.0", LengthAnalyzer)})
        done, = await runner.run([job])
        self.assertEqual((done.status, done.error_code, done.attempt_no), ("failed", "save_error", 2))
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 0)
