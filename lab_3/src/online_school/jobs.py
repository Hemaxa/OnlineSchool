# одно задание описывает одну попытку анализа конкретной версии сдачи

from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from enum import StrEnum
from math import isfinite
from uuid import uuid4

from online_school.errors import ConflictError, NotFoundError, SchemaError, StateError
from online_school.models import AnalysisReport, Submission


class Status(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class AnalysisJob:
    job_id: str
    submission_id: str
    submission_hash: str
    analyzer_id: str
    config_hash: str
    idempotency_key: str
    attempt_no: int
    timeout: float
    status: Status
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None


class JobRepository(ABC):
    # правила переходов одинаковы для памяти и базы данных
    @abstractmethod
    def get(self, submission_id: str) -> Submission | None: ...

    @abstractmethod
    def get_job(self, job_id: str) -> AnalysisJob: ...

    @abstractmethod
    def by_key(self, key: str) -> AnalysisJob | None: ...

    @abstractmethod
    def get_report(self, job_id: str) -> AnalysisReport | None: ...

    @abstractmethod
    def _next_attempt(self, submission_id: str, analyzer_id: str, config_hash: str) -> int: ...

    @abstractmethod
    def _insert(self, job: AnalysisJob) -> None: ...

    @abstractmethod
    def _update(self, job: AnalysisJob, previous: Status, report: AnalysisReport | None) -> None: ...

    def create(
        self, submission_id: str, analyzer_id: str, config_hash: str, key: str, timeout: float,
    ) -> tuple[AnalysisJob, bool]:
        if not key.strip():
            raise SchemaError("Нужен непустой ключ.", "idempotency_key")
        if not isfinite(timeout) or timeout <= 0:
            raise SchemaError("Тайм-аут должен быть положительным.", "timeout")
        submission = self.get(submission_id)
        if submission is None:
            raise NotFoundError("Сдача не найдена.", "submission_id")
        previous = self.by_key(key)
        if previous is not None:
            payload = (previous.submission_hash, previous.analyzer_id, previous.config_hash)
            if payload != (submission.content_hash, analyzer_id, config_hash):
                raise ConflictError("Ключ уже связан с другим запросом.", "idempotency_key")
            return previous, False
        job = AnalysisJob(
            job_id=uuid4().hex, submission_id=submission_id, submission_hash=submission.content_hash,
            analyzer_id=analyzer_id, config_hash=config_hash, idempotency_key=key,
            attempt_no=self._next_attempt(submission_id, analyzer_id, config_hash),
            timeout=timeout, status=Status.PENDING, created_at=now(),
        )
        self._insert(job)
        return job, True

    def start(self, job_id: str) -> AnalysisJob:
        job = self.get_job(job_id)
        if job.status != Status.PENDING:
            raise StateError("Начать можно только ожидающее задание.", "status")
        running = replace(job, status=Status.RUNNING, started_at=now())
        self._update(running, job.status, None)
        return running

    def finish(
        self, job_id: str, status: Status, *,
        report: AnalysisReport | None = None, error: str | None = None,
    ) -> AnalysisJob:
        job = self.get_job(job_id)
        if job.status == Status.PENDING:
            allowed = (Status.CANCELLED, Status.FAILED)
        elif job.status == Status.RUNNING:
            allowed = (Status.SUCCEEDED, Status.FAILED, Status.CANCELLED, Status.TIMED_OUT)
        else:
            allowed = ()
        if status not in allowed:
            raise StateError(f"Недопустимый переход {job.status} → {status}.", "status")
        if status == Status.SUCCEEDED:
            if (report is None or error is not None or report.submission_id != job.submission_id
                    or report.analyzer_id != job.analyzer_id):
                raise StateError("Для успеха нужен отчёт этого задания.", "report")
        elif report is not None:
            raise StateError("Отчёт допустим только при успехе.", "report")
        finished = replace(job, status=status, finished_at=now(), error=error)
        self._update(finished, job.status, report)
        return finished
