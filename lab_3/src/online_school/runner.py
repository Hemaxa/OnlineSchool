# сначала набираем ограниченный пакет, затем запускаем его в одном цикле событий

import asyncio
from concurrent.futures import Executor

from online_school.adapters import SyncAdapter
from online_school.contracts import AssignmentLookup
from online_school.errors import NotFoundError, QueueFullError, StateError
from online_school.jobs import AnalysisJob, JobRepository, Status
from online_school.models import Assignment, Submission


class JobRunner:
    def __init__(
        self, repository: JobRepository, assignments: AssignmentLookup, adapter: SyncAdapter,
        *, concurrency_limit: int = 3, queue_limit: int = 20,
    ) -> None:
        if concurrency_limit < 1 or queue_limit < 1:
            raise ValueError("Оба лимита должны быть положительными.")
        self.repository = repository
        self.assignments = assignments
        self.adapter = adapter
        self.concurrency_limit = concurrency_limit
        self.queue_limit = queue_limit
        self._pending: dict[str, tuple[Submission, Assignment]] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    def submit(self, submission_id: str, key: str, timeout: float = 10) -> AnalysisJob:
        if self._tasks:
            raise StateError("Сначала завершите текущий пакет.")
        submission = self.repository.get(submission_id)
        if submission is None:
            raise NotFoundError("Сдача не найдена.", "submission_id")
        assignment = self.assignments.get(submission.assignment_id)
        if assignment is None:
            raise NotFoundError("Не найдены условия задания.", "assignment_id")
        # повтор уже принятого ключа не занимает ещё одно место
        if len(self._pending) >= self.queue_limit and self.repository.by_key(key) is None:
            raise QueueFullError("В очереди нет места.", "queue_limit")
        job, created = self.repository.create(
            submission_id, self.adapter.analyzer_id, self.adapter.config_hash(assignment), key, timeout,
        )
        if created:
            self._pending[job.job_id] = (submission, assignment)
        return job

    def cancel(self, job_id: str) -> bool:
        if job_id in self._pending:
            self.repository.finish(job_id, Status.CANCELLED)
            del self._pending[job_id]
            return True
        task = self._tasks.get(job_id)
        return task is not None and task.cancel()

    async def _execute(self, job_id: str, slots: asyncio.Semaphore, pool: Executor) -> None:
        async with slots:
            if job_id not in self._pending:
                return
            submission, assignment = self._pending.pop(job_id)
            job = self.repository.start(job_id)
            try:
                async with asyncio.timeout(job.timeout):
                    report = await self.adapter.analyze(submission, assignment, pool)
            except asyncio.CancelledError:
                self.repository.finish(job_id, Status.CANCELLED)
                raise
            except TimeoutError:
                self.repository.finish(job_id, Status.TIMED_OUT, error="timeout")
            except Exception:
                self.repository.finish(job_id, Status.FAILED, error="analyzer_error")
            else:
                try:
                    self.repository.finish(job_id, Status.SUCCEEDED, report=report)
                except Exception:
                    # после отката можно отдельно зафиксировать неудачную попытку
                    self.repository.finish(job_id, Status.FAILED, error="save_error")

    async def run(self) -> None:
        if self._tasks:
            raise StateError("Пакет уже выполняется.")
        if not self._pending:
            return
        slots = asyncio.Semaphore(self.concurrency_limit)
        try:
            pool = self.adapter.executor(self.concurrency_limit)
            try:
                async with asyncio.TaskGroup() as group:
                    for job_id in self._pending:
                        self._tasks[job_id] = group.create_task(self._execute(job_id, slots, pool))
            finally:
                # отмена ожидания не останавливает уже запущенный синхронный вызов
                await asyncio.to_thread(pool.shutdown, wait=True, cancel_futures=True)
        finally:
            # при остановке часть заданий могла ещё ждать семафора
            self._tasks.clear()
            for job_id in list(self._pending):
                self.cancel(job_id)
