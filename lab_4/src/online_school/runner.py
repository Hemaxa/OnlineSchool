# один процесс управляет очередью, рабочие потоки и процессы получают только данные анализа

import asyncio
from collections.abc import Callable, Iterable
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import AsyncExitStack
from time import time
import random
import sqlite3

from online_school.journal import Job, Journal
from online_school.plugins import Plugin, analyze, registry
from online_school.policy import PermanentError, TransientError


class Runner:
    def __init__(
        self, journal: Journal, *, concurrency: int = 3, plugins: dict[str, Plugin] | None = None,
        sample: Callable[[], float] = random.random, checkpoint: Callable[[str], None] | None = None,
    ) -> None:
        if concurrency < 1:
            raise ValueError("Нужен положительный лимит.")
        self.journal = journal
        self.concurrency = concurrency
        self.plugins = registry() if plugins is None else plugins
        self.sample = sample
        self.checkpoint = checkpoint

    def _retry(self, job: Job, code: str) -> Job:
        delay = job.policy.delay(job.attempt_no, self.sample) if job.attempt_no < job.policy.max_attempts else None
        return self.journal.fail(job, code, delay)

    async def _process(self, job: Job, slots: asyncio.Semaphore, pools: dict) -> None:
        # при наличии отчёта требуется только подтверждение, без повторного анализа
        if job.status == "awaiting_ack":
            self.journal.acknowledge(job)
            return
        if job.status == "running":
            job = self._retry(job, "interrupted")
        try:
            while job.status in ("pending", "retry_wait"):
                if job.status == "retry_wait":
                    await asyncio.sleep(max(0, job.next_run - time()))
                async with slots:
                    job = self.journal.start(job)
                    plugin = self.plugins.get(job.analyzer_id)
                    if plugin is None or plugin.version != job.analyzer_version:
                        self.journal.fail(job, "plugin_version")
                        return
                    submission = self.journal.get(job.submission_id)
                    if submission is None or submission.content_hash != job.submission_hash:
                        self.journal.fail(job, "submission_changed")
                        return
                    try:
                        async with asyncio.timeout(job.policy.timeout):
                            report = await asyncio.get_running_loop().run_in_executor(
                                pools[plugin.cpu], analyze, plugin, job.analyzer_id, submission,
                                job.assignment, job.attempt_no,
                            )
                    except TimeoutError:
                        job = self._retry(job, "timeout")
                    except TransientError:
                        job = self._retry(job, "unavailable")
                    except PermanentError as error:
                        code = "invalid_code" if error.args == ("invalid_code",) else "invalid_result"
                        job = self.journal.fail(job, code)
                    except Exception:
                        # не переносим в журнал сообщение исключения стороннего плагина
                        job = self.journal.fail(job, "plugin_error")
                    else:
                        if self.checkpoint:
                            self.checkpoint("before-save")
                        try:
                            job = self.journal.save(job, report)
                        except sqlite3.Error:
                            # после неоднозначного сбоя проверяем, успела ли пройти фиксация
                            job = self.journal.job(job.job_id)
                            if job.status == "running":
                                job = self._retry(job, "save_error")
                                continue
                            if job.status != "awaiting_ack":
                                return
                        if self.checkpoint:
                            self.checkpoint("after-save")
                        self.journal.acknowledge(job)
                        return
        except asyncio.CancelledError:
            if job.status in ("pending", "retry_wait", "running"):
                self.journal.cancel(job)
            raise

    async def run(self, jobs: Iterable[Job]) -> list[Job]:
        unique = {job.job_id: self.journal.job(job.job_id) for job in jobs}
        waiting = [job for job in unique.values() if job.unfinished]
        slots = asyncio.Semaphore(self.concurrency)
        async with AsyncExitStack() as stack:
            pools = {}
            for job in waiting:
                plugin = self.plugins.get(job.analyzer_id)
                if plugin and plugin.cpu not in pools:
                    factory = ProcessPoolExecutor if plugin.cpu else ThreadPoolExecutor
                    pools[plugin.cpu] = factory(max_workers=self.concurrency)
                    stack.push_async_callback(asyncio.to_thread, pools[plugin.cpu].shutdown, cancel_futures=True)
            try:
                async with asyncio.TaskGroup() as group:
                    for job in waiting:
                        group.create_task(self._process(job, slots, pools))
            except* sqlite3.Error as errors:
                raise sqlite3.DatabaseError("Журнал недоступен.") from errors
        return [self.journal.job(job_id) for job_id in unique]
