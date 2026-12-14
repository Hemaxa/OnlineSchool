from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from online_school.errors import ConflictError, StateError
from online_school.journal import Journal, open_journal
from online_school.parsing import validate_submission
from online_school.plugins import analyze, registry
from online_school.policy import RetryPolicy
from tests.helpers import assignment, submission_data


class JournalTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "test.sqlite3"
        self.store = Journal(self.path)
        self.addCleanup(self.store.close)
        self.submission = validate_submission(submission_data())
        self.store.add(self.submission)
        self.job = self.submit()
        self.report = analyze(registry()["template"], "template", self.submission, assignment(), 1)

    def submit(self, name="template"):
        return self.store.enqueue(self.submission, assignment(), name, "1.0.0",
                                  RetryPolicy(), "key", uuid4().hex)

    def test_key_and_canonical_result_are_idempotent(self) -> None:
        self.assertEqual(self.submit(), self.job)
        with self.assertRaises(ConflictError):
            self.submit("length")
        active = self.store.start(self.job)
        saved = self.store.save(active, self.report)
        self.assertEqual(self.store.save(active, self.report), saved)
        done = self.store.acknowledge(saved)
        self.assertEqual(self.submit(), done)
        self.assertEqual(self.store.save(active, self.report), done)
        self.assertEqual(self.store.acknowledge(saved), done)
        with self.assertRaises(ConflictError):
            self.store.save(active, replace(self.report, similarity=0.1))
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 1)
        self.assertEqual(len(self.store.diagnostics()["events"]), 4)

    def test_stale_attempt_cannot_publish(self) -> None:
        active = self.store.start(self.job)
        queued = self.store.fail(active, "unavailable", delay=0)
        self.store.start(queued)
        with self.assertRaises(StateError):
            self.store.save(active, self.report)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 0)

    def test_rollback_includes_journal_event(self) -> None:
        active = self.store.start(self.job)
        self.store.db.execute("""
            CREATE TRIGGER reject BEFORE INSERT ON reports BEGIN SELECT RAISE(ABORT, 'fail'); END
        """)
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.save(active, self.report)
        self.assertEqual(self.store.job(active.job_id), active)
        self.assertEqual(self.store.diagnostics()["events"][-1]["status"], "running")

    def test_one_worker_and_simultaneous_reader(self) -> None:
        with open_journal(self.path, worker=True):
            with self.assertRaises(StateError), open_journal(self.path, worker=True):
                self.fail("Второй исполнитель получил блокировку.")
            with open_journal(self.path) as reader:
                self.assertEqual(reader.job(self.job.job_id), self.job)
