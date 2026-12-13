# в памяти храним неизменяемые снимки, обновляем их в потоке цикла событий

from online_school.errors import NotFoundError, StateError
from online_school.jobs import AnalysisJob, JobRepository, Status
from online_school.models import AnalysisReport
from online_school.repositories import InMemorySubmissionRepository


class MemoryRepository(InMemorySubmissionRepository, JobRepository):
    def __init__(self) -> None:
        super().__init__()
        self._jobs: dict[str, AnalysisJob] = {}
        self._keys: dict[str, str] = {}
        self._reports: dict[str, AnalysisReport] = {}

    def get_job(self, job_id: str) -> AnalysisJob:
        if job_id not in self._jobs:
            raise NotFoundError("Задание не найдено.", "job_id")
        return self._jobs[job_id]

    def by_key(self, key: str) -> AnalysisJob | None:
        return self._jobs[self._keys[key]] if key in self._keys else None

    def get_report(self, job_id: str) -> AnalysisReport | None:
        return self._reports.get(job_id)

    def _next_attempt(self, submission_id: str, analyzer_id: str, config_hash: str) -> int:
        return 1 + sum(
            (job.submission_id, job.analyzer_id, job.config_hash) == (submission_id, analyzer_id, config_hash)
            for job in self._jobs.values()
        )

    def _insert(self, job: AnalysisJob) -> None:
        self._jobs[job.job_id] = job
        self._keys[job.idempotency_key] = job.job_id

    def _update(self, job: AnalysisJob, previous: Status, report: AnalysisReport | None) -> None:
        if self.get_job(job.job_id).status != previous:
            raise StateError("Статус уже изменился.", "status")
        if report is not None:
            self._reports[job.job_id] = report
        self._jobs[job.job_id] = job
