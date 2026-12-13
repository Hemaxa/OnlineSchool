import asyncio
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from online_school.adapters import SlowAdapter, SyncAdapter, analyze_sync
from online_school.errors import ConflictError, NotFoundError, SchemaError, StateError
from online_school.jobs import Status
from online_school.memory import MemoryRepository
from online_school.parsing import validate_submission
from online_school.repositories import InMemoryAssignmentRepository
from online_school.runner import JobRunner
from online_school.sqlite_repository import SQLiteRepository, open_repository
from tests.helpers import assignment, submission_data


class RepositoryContract:
    def setUp(self) -> None:
        self.store = self.make_store()
        self.original = validate_submission(submission_data())
        self.store.add(self.original)
        self.report = analyze_sync(self.original, assignment(), "template")

    def create(self, key="key", submission_id="sub-001", analyzer="template", config="config"):
        return self.store.create(submission_id, analyzer, config, key, 5)

    def test_original_cannot_be_overwritten(self) -> None:
        with self.assertRaises(ConflictError):
            self.store.add(replace(self.original, code="print(0)"))
        self.assertEqual(self.store.get("sub-001"), self.original)
        self.assertEqual(self.store.all(), (self.original,))
        self.assertEqual(len(self.store), 1)

    def test_unknown_submission_job_and_empty_key(self) -> None:
        with self.assertRaises(NotFoundError):
            self.create(submission_id="unknown")
        with self.assertRaises(NotFoundError):
            self.store.get_job("unknown")
        with self.assertRaises(SchemaError):
            self.create(key="  ")

    def test_same_key_replays_original_and_rejects_changed_payload(self) -> None:
        job, created = self.create()
        self.assertTrue(created)
        self.assertEqual(self.create(), (job, False))
        self.store.add(replace(self.original, submission_id="sub-002"))
        for changes in ({"submission_id": "sub-002"}, {"analyzer": "length"}, {"config": "new"}):
            with self.subTest(**changes), self.assertRaises(ConflictError):
                self.create(**changes)
        self.assertEqual(self.store.by_key("key"), job)

    def test_failed_attempt_is_preserved_when_retrying(self) -> None:
        job, _ = self.create()
        self.store.start(job.job_id)
        failed = self.store.finish(job.job_id, Status.FAILED, error="analyzer_error")
        self.assertEqual(self.create(), (failed, False))
        retry, created = self.create(key="retry")
        self.assertTrue(created)
        self.assertNotEqual(job.job_id, retry.job_id)
        self.assertEqual((job.attempt_no, retry.attempt_no), (1, 2))
        self.store.start(retry.job_id)
        self.store.finish(retry.job_id, Status.SUCCEEDED, report=self.report)
        self.assertEqual(self.store.get_job(job.job_id), failed)
        self.assertIsNone(self.store.get_report(job.job_id))
        self.assertEqual(self.store.get_report(retry.job_id), self.report)

    def test_terminal_state_and_report_are_immutable(self) -> None:
        job, _ = self.create()
        with self.assertRaises(StateError):
            self.store.finish(job.job_id, Status.SUCCEEDED, report=self.report)
        running = self.store.start(job.job_id)
        for report in (None, replace(self.report, submission_id="other"), replace(self.report, analyzer_id="other")):
            with self.assertRaises(StateError):
                self.store.finish(job.job_id, Status.SUCCEEDED, report=report)
        with self.assertRaises(StateError):
            self.store.finish(job.job_id, Status.FAILED, report=self.report)
        self.assertEqual(self.store.get_job(job.job_id), running)
        self.assertIsNone(self.store.get_report(job.job_id))
        saved = self.store.finish(job.job_id, Status.SUCCEEDED, report=self.report)
        with self.assertRaises(StateError):
            self.store.start(job.job_id)
        with self.assertRaises(StateError):
            self.store.finish(job.job_id, Status.CANCELLED)
        self.assertEqual(self.create(), (saved, False))
        self.assertEqual(self.store.get_report(job.job_id), self.report)

    def test_runner_does_not_rerun_failed_key(self) -> None:
        assignments = InMemoryAssignmentRepository([assignment()])
        runner = JobRunner(self.store, assignments, SlowAdapter(fail=True))
        first = runner.submit("sub-001", "first")
        asyncio.run(runner.run())
        retry = JobRunner(self.store, assignments, SlowAdapter())
        self.assertEqual(retry.submit("sub-001", "first").status, Status.FAILED)
        second = retry.submit("sub-001", "second")
        asyncio.run(retry.run())
        self.assertEqual(self.store.get_job(first.job_id).status, Status.FAILED)
        self.assertEqual(self.store.get_job(second.job_id).status, Status.SUCCEEDED)
        self.assertEqual(second.attempt_no, 2)


class MemoryTests(RepositoryContract, unittest.TestCase):
    def make_store(self):
        return MemoryRepository()


class SQLiteTests(RepositoryContract, unittest.TestCase):
    def make_store(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "school.sqlite3"
        store = SQLiteRepository(self.path)
        self.addCleanup(store.close)
        return store

    def break_report_insert(self) -> None:
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("""
                CREATE TRIGGER reject_report BEFORE INSERT ON reports
                BEGIN SELECT RAISE(ABORT, 'test failure'); END
            """)

    def test_insert_failure_rolls_back_succeeded_status(self) -> None:
        job, _ = self.create()
        running = self.store.start(job.job_id)
        self.break_report_insert()
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.finish(job.job_id, Status.SUCCEEDED, report=self.report)
        with closing(SQLiteRepository(self.path)) as reader:
            self.assertEqual(reader.get_job(job.job_id), running)
            self.assertIsNone(reader.get_report(job.job_id))

    def test_save_failure_becomes_failed_after_rollback(self) -> None:
        self.break_report_insert()
        assignments = InMemoryAssignmentRepository([assignment()])
        runner = JobRunner(self.store, assignments, SyncAdapter("template"))
        job = runner.submit("sub-001", "broken")
        asyncio.run(runner.run())
        saved = self.store.get_job(job.job_id)
        self.assertEqual((saved.status, saved.error), (Status.FAILED, "save_error"))
        self.assertIsNone(self.store.get_report(job.job_id))

    def test_recovery_after_interruption_preserves_history(self) -> None:
        pending, _ = self.create("pending")
        active, _ = self.create("active")
        done, _ = self.create("done")
        self.store.start(active.job_id)
        self.store.start(done.job_id)
        saved = self.store.finish(done.job_id, Status.SUCCEEDED, report=self.report)
        self.store.close()
        with open_repository(self.path) as reader:
            for job in (pending, active):
                interrupted = reader.get_job(job.job_id)
                self.assertEqual((interrupted.status, interrupted.error), (Status.FAILED, "interrupted"))
                self.assertIsNotNone(interrupted.finished_at)
            self.assertEqual(reader.recover(), 0)
            self.assertEqual(reader.get_job(done.job_id), saved)
            self.assertEqual(reader.get_report(done.job_id), self.report)
            self.assertEqual(reader.get("sub-001"), self.original)

    def test_reader_cannot_interrupt_live_runner(self) -> None:
        with open_repository(self.path, analyze=True) as writer:
            job, _ = writer.create("sub-001", "template", "config", "active", 5)
            running = writer.start(job.job_id)
            with open_repository(self.path) as reader:
                self.assertEqual(reader.get_job(job.job_id), running)
            with self.assertRaises(StateError), open_repository(self.path, analyze=True):
                self.fail("Вторая запись в тот же пакет не должна начаться.")
            self.assertEqual(writer.get_job(job.job_id), running)
