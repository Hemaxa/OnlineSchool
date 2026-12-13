# исходники и отчёты храним в JSON, поля задания доступны для поиска в SQLite

from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3

from online_school.errors import ConflictError, NotFoundError, StateError
from online_school.jobs import AnalysisJob, JobRepository, Status, now
from online_school.models import AnalysisReport, Evidence, RubricFeedback, Submission
from online_school.parsing import parse_submission


SCHEMA = """
CREATE TABLE IF NOT EXISTS submissions (
    submission_id TEXT PRIMARY KEY,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    submission_id TEXT NOT NULL REFERENCES submissions(submission_id),
    submission_hash TEXT NOT NULL,
    analyzer_id TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    attempt_no INTEGER NOT NULL CHECK (attempt_no > 0),
    timeout REAL NOT NULL CHECK (timeout > 0),
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'succeeded', 'failed', 'cancelled', 'timed_out')),
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    error TEXT,
    UNIQUE (submission_id, analyzer_id, config_hash, attempt_no)
);
CREATE TABLE IF NOT EXISTS reports (
    job_id TEXT PRIMARY KEY REFERENCES jobs(job_id),
    data TEXT NOT NULL
);
"""


def read_job(row: sqlite3.Row) -> AnalysisJob:
    data = dict(row)
    data["status"] = Status(data["status"])
    return AnalysisJob(**data)


class SQLiteRepository(JobRepository):
    def __init__(self, path: Path) -> None:
        self._db = sqlite3.connect(path)
        self._db.row_factory = sqlite3.Row
        try:
            self._db.execute("PRAGMA foreign_keys = ON")
            self._db.executescript(SCHEMA)
        except sqlite3.Error:
            self.close()
            raise

    def close(self) -> None:
        self._db.close()

    def get(self, submission_id: str) -> Submission | None:
        query = "SELECT data FROM submissions WHERE submission_id = ?"
        row = self._db.execute(query, (submission_id,)).fetchone()
        return parse_submission(row["data"]) if row else None

    def add(self, submission: Submission) -> None:
        payload = asdict(submission)
        payload["timestamp"] = submission.timestamp.isoformat()
        data = json.dumps(payload, ensure_ascii=False)
        try:
            with self._db:
                self._db.execute("INSERT INTO submissions VALUES (?, ?)", (submission.submission_id, data))
        except sqlite3.IntegrityError as error:
            raise ConflictError("Идентификатор уже занят.", "submission_id") from error

    def all(self) -> tuple[Submission, ...]:
        rows = self._db.execute("SELECT data FROM submissions ORDER BY rowid")
        return tuple(parse_submission(row["data"]) for row in rows)

    def __len__(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM submissions").fetchone()[0]

    def get_job(self, job_id: str) -> AnalysisJob:
        row = self._db.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        if row is None:
            raise NotFoundError("Задание не найдено.", "job_id")
        return read_job(row)

    def by_key(self, key: str) -> AnalysisJob | None:
        row = self._db.execute("SELECT * FROM jobs WHERE idempotency_key = ?", (key,)).fetchone()
        return read_job(row) if row else None

    def get_report(self, job_id: str) -> AnalysisReport | None:
        row = self._db.execute("SELECT data FROM reports WHERE job_id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        data = json.loads(row["data"])
        data["rubric_feedback"] = tuple(RubricFeedback(**item) for item in data["rubric_feedback"])
        data["evidence"] = tuple(Evidence(**item) for item in data["evidence"])
        return AnalysisReport(**data)

    def create(
        self, submission_id: str, analyzer_id: str, config_hash: str, key: str, timeout: float,
    ) -> tuple[AnalysisJob, bool]:
        # поиск ключа, расчёт номера попытки и вставка идут под одной блокировкой
        with self._db:
            self._db.execute("BEGIN IMMEDIATE")
            return super().create(submission_id, analyzer_id, config_hash, key, timeout)

    def _next_attempt(self, submission_id: str, analyzer_id: str, config_hash: str) -> int:
        query = """
            SELECT COALESCE(MAX(attempt_no), 0) + 1 FROM jobs
            WHERE submission_id = ? AND analyzer_id = ? AND config_hash = ?
        """
        return self._db.execute(query, (submission_id, analyzer_id, config_hash)).fetchone()[0]

    def _insert(self, job: AnalysisJob) -> None:
        self._db.execute("""
            INSERT INTO jobs (job_id, submission_id, submission_hash, analyzer_id, config_hash,
                              idempotency_key, attempt_no, timeout, status, created_at)
            VALUES (:job_id, :submission_id, :submission_hash, :analyzer_id, :config_hash,
                    :idempotency_key, :attempt_no, :timeout, :status, :created_at)
        """, asdict(job))

    def _update(self, job: AnalysisJob, previous: Status, report: AnalysisReport | None) -> None:
        # выход из блока фиксирует обе записи, исключение откатывает обе
        with self._db:
            cursor = self._db.execute("""
                UPDATE jobs SET status = ?, started_at = ?, finished_at = ?, error = ?
                WHERE job_id = ? AND status = ?
            """, (job.status, job.started_at, job.finished_at, job.error, job.job_id, previous))
            if cursor.rowcount != 1:
                raise StateError("Статус уже изменился.", "status")
            if report is not None:
                data = json.dumps(report.to_dict(), ensure_ascii=False, allow_nan=False)
                self._db.execute("INSERT INTO reports VALUES (?, ?)", (job.job_id, data))

    def has_unfinished(self) -> bool:
        query = "SELECT 1 FROM jobs WHERE status IN ('pending', 'running') LIMIT 1"
        return self._db.execute(query).fetchone() is not None

    def recover(self) -> int:
        with self._db:
            cursor = self._db.execute("""
                UPDATE jobs SET status = 'failed', finished_at = ?, error = 'interrupted'
                WHERE status IN ('pending', 'running')
            """, (now(),))
            return cursor.rowcount


@contextmanager
def open_repository(path: Path, *, analyze: bool = False) -> Iterator[SQLiteRepository]:
    # отдельная блокировка не мешает другому процессу читать текущий статус
    with closing(SQLiteRepository(path)) as repository:
        if not analyze and not repository.has_unfinished():
            yield repository
            return
        # даём короткой проверке восстановления закончиться перед запуском пакета
        with closing(sqlite3.connect(f"{path}.lock", timeout=0.25 if analyze else 0)) as lock:
            try:
                lock.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as error:
                if error.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                    raise
                if analyze:
                    raise StateError("В этой базе уже выполняется пакет.", "db") from error
            else:
                repository.recover()
                if not analyze:
                    lock.rollback()
            yield repository
