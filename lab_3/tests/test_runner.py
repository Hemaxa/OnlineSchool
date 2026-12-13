import asyncio
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import replace
import threading
import unittest
from unittest.mock import patch

from online_school.adapters import SlowAdapter, SyncAdapter
from online_school.errors import ConflictError, QueueFullError, SchemaError
from online_school.jobs import Status
from online_school.memory import MemoryRepository
from online_school.models import AnalysisReport, Assignment, Submission
from online_school.parsing import validate_submission
from online_school.repositories import InMemoryAssignmentRepository
from online_school.runner import JobRunner
from tests.helpers import assignment, submission_data


class RunnerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.store = MemoryRepository()
        self.assignments = InMemoryAssignmentRepository([assignment()])
        self.original = validate_submission(submission_data())
        for index in range(20):
            self.store.add(replace(self.original, submission_id=str(index)))

    def runner(self, adapter: SyncAdapter, **limits: int) -> JobRunner:
        return JobRunner(self.store, self.assignments, adapter, **limits)

    async def test_twenty_jobs_with_three_slots(self) -> None:
        gate = asyncio.Event()
        adapter = SlowAdapter(gate=gate)
        runner = self.runner(adapter, concurrency_limit=3, queue_limit=20)
        jobs = [runner.submit(str(i), f"key-{i}") for i in range(20)]
        self.assertTrue(all(job.status == Status.PENDING for job in jobs))
        task = asyncio.create_task(runner.run())
        try:
            await asyncio.wait_for(adapter.started.wait(), 2)
            self.assertEqual(adapter.active, 3)
            statuses = [self.store.get_job(job.job_id).status for job in jobs]
            self.assertEqual(statuses.count(Status.PENDING), 17)
        finally:
            gate.set()
            await task
        self.assertEqual((adapter.peak, adapter.active), (3, 0))
        for job in jobs:
            saved = self.store.get_job(job.job_id)
            self.assertEqual(saved.status, Status.SUCCEEDED)
            self.assertLessEqual(saved.created_at, saved.started_at)
            self.assertLessEqual(saved.started_at, saved.finished_at)
            self.assertIsNotNone(self.store.get_report(job.job_id))

    async def test_overflow_preserves_submission_and_does_not_consume_key(self) -> None:
        runner = self.runner(SlowAdapter(), queue_limit=1)
        job = runner.submit("0", "a")
        self.assertEqual(runner.submit("0", "a"), job)
        with self.assertRaises(ConflictError):
            runner.submit("1", "a")
        with self.assertRaises(QueueFullError):
            runner.submit("1", "b")
        self.assertIsNone(self.store.by_key("b"))
        self.assertEqual(self.store.get("1"), replace(self.original, submission_id="1"))
        self.assertTrue(runner.cancel(job.job_id))
        self.assertFalse(runner.cancel(job.job_id))
        self.assertEqual(self.store.get_job(job.job_id).status, Status.CANCELLED)
        self.assertIsNone(self.store.get_job(job.job_id).started_at)
        retry = runner.submit("1", "b")
        await runner.run()
        self.assertEqual(self.store.get_job(retry.job_id).status, Status.SUCCEEDED)

    async def test_cancel_running_and_waiting(self) -> None:
        adapter = SlowAdapter(gate=asyncio.Event())
        runner = self.runner(adapter, concurrency_limit=1)
        first = runner.submit("0", "a")
        second = runner.submit("1", "b")
        task = asyncio.create_task(runner.run())
        await asyncio.wait_for(adapter.started.wait(), 2)
        self.assertTrue(runner.cancel(second.job_id))
        self.assertTrue(runner.cancel(first.job_id))
        await asyncio.wait_for(task, 2)
        self.assertEqual(adapter.active, 0)
        for job in (first, second):
            self.assertEqual(self.store.get_job(job.job_id).status, Status.CANCELLED)
            self.assertIsNone(self.store.get_report(job.job_id))
        self.assertIsNotNone(self.store.get_job(first.job_id).started_at)
        self.assertIsNone(self.store.get_job(second.job_id).started_at)

    async def test_cancelling_batch_propagates_and_cleans_up(self) -> None:
        adapter = SlowAdapter(gate=asyncio.Event())
        runner = self.runner(adapter, concurrency_limit=1)
        jobs = [runner.submit(str(i), str(i)) for i in range(4)]
        task = asyncio.create_task(runner.run())
        await asyncio.wait_for(adapter.started.wait(), 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(adapter.active, 0)
        for job in jobs:
            self.assertEqual(self.store.get_job(job.job_id).status, Status.CANCELLED)

    async def test_timeout_cleans_up_hanging_adapter(self) -> None:
        adapter = SlowAdapter(gate=asyncio.Event())
        runner = self.runner(adapter)
        job = runner.submit("0", "timeout", timeout=0.02)
        await asyncio.wait_for(runner.run(), 2)
        saved = self.store.get_job(job.job_id)
        self.assertEqual((saved.status, saved.error), (Status.TIMED_OUT, "timeout"))
        self.assertEqual(adapter.active, 0)
        self.assertIsNone(self.store.get_report(job.job_id))

    async def test_one_error_does_not_stop_other_jobs(self) -> None:
        class OneFailure(SlowAdapter):
            async def analyze(self, submission: Submission, assignment: Assignment, pool: Executor) -> AnalysisReport:
                if submission.submission_id == "1":
                    raise RuntimeError("Ошибка одной сдачи.")
                return await super().analyze(submission, assignment, pool)

        runner = self.runner(OneFailure(), concurrency_limit=1)
        jobs = [runner.submit(str(i), str(i)) for i in range(3)]
        await runner.run()
        self.assertEqual([self.store.get_job(j.job_id).status for j in jobs],
                         [Status.SUCCEEDED, Status.FAILED, Status.SUCCEEDED])
        self.assertEqual(self.store.get_job(jobs[1].job_id).error, "analyzer_error")

    async def test_sync_analyzers_use_original_submission(self) -> None:
        original = self.store.get("0")
        for name in ("length", "template", "features"):
            with self.subTest(analyzer=name):
                runner = self.runner(SyncAdapter(name))
                job = runner.submit("0", name)
                await runner.run()
                report = self.store.get_report(job.job_id)
                self.assertEqual(report.analyzer_id, name)
                self.assertEqual(report.submission_id, "0")
                self.assertEqual(self.store.get("0"), original)
                if name == "features":
                    self.assertEqual([item.criterion for item in report.rubric_feedback], ["token", "ast"])
                    self.assertEqual([item.start_line for item in report.evidence], [1, 3])

    async def test_invalid_limits_and_timeouts(self) -> None:
        for option in ("concurrency_limit", "queue_limit"):
            with self.assertRaises(ValueError):
                self.runner(SlowAdapter(), **{option: 0})
        for timeout in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(SchemaError):
                self.runner(SlowAdapter()).submit("0", "bad", timeout)
        self.assertIsNone(self.store.by_key("bad"))

    async def test_cancelled_thread_finishes_before_pool_closes(self) -> None:
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        closing = asyncio.Event()
        release = threading.Event()
        finished = threading.Event()

        def blocking_call(*args):
            loop.call_soon_threadsafe(started.set)
            release.wait(timeout=5)
            finished.set()

        class TestPool(ThreadPoolExecutor):
            def shutdown(self, **options) -> None:
                loop.call_soon_threadsafe(closing.set)
                super().shutdown(**options)

        adapter = SyncAdapter("length")
        runner = self.runner(adapter)
        job = runner.submit("0", "thread")
        with patch.object(adapter, "executor", TestPool), patch("online_school.adapters.analyze_sync", blocking_call):
            batch = asyncio.create_task(runner.run())
            try:
                await asyncio.wait_for(started.wait(), 2)
                self.assertTrue(runner.cancel(job.job_id))
                await asyncio.wait_for(closing.wait(), 2)
                self.assertFalse(finished.is_set())
                self.assertFalse(batch.done())
            finally:
                release.set()
                await batch
        self.assertTrue(finished.is_set())
        self.assertEqual(self.store.get_job(job.job_id).status, Status.CANCELLED)
        self.assertIsNone(self.store.get_report(job.job_id))
