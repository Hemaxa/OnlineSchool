# состояние задания и события изменяются в одной транзакции

from collections import Counter
from contextlib import closing, contextmanager
from collections.abc import Iterator
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from time import time
from uuid import uuid4

from online_school.errors import ConflictError, NotFoundError, SchemaError, StateError
from online_school.models import AnalysisReport, Assignment, Submission
from online_school.parsing import parse_submission
from online_school.plugins import validate_report
from online_school.policy import RetryPolicy


SCHEMA = """
CREATE TABLE IF NOT EXISTS submissions (
    submission_id TEXT PRIMARY KEY, data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY, correlation_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    submission_id TEXT NOT NULL REFERENCES submissions, submission_hash TEXT NOT NULL,
    analyzer_id TEXT NOT NULL, analyzer_version TEXT NOT NULL, config_hash TEXT NOT NULL,
    assignment TEXT NOT NULL, policy TEXT NOT NULL,
    status TEXT NOT NULL, attempt_no INTEGER NOT NULL,
    created_at REAL NOT NULL, updated_at REAL NOT NULL, next_run REAL NOT NULL,
    error_code TEXT
);
CREATE TABLE IF NOT EXISTS events (
    event_id INTEGER PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs,
    attempt_no INTEGER NOT NULL, status TEXT NOT NULL, created_at REAL NOT NULL,
    duration_ms REAL NOT NULL, error_code TEXT
);
CREATE TABLE IF NOT EXISTS reports (
    report_id TEXT PRIMARY KEY, job_id TEXT NOT NULL UNIQUE REFERENCES jobs,
    attempt_no INTEGER NOT NULL, data TEXT NOT NULL
);
PRAGMA user_version = 4;
"""

REVIEW_SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    decision_id TEXT PRIMARY KEY, report_id TEXT NOT NULL REFERENCES reports,
    teacher_id TEXT NOT NULL, outcome TEXT NOT NULL,
    rationale TEXT NOT NULL, created_at TEXT NOT NULL, feedback TEXT NOT NULL,
    CHECK (outcome IN ('no_issue', 'needs_clarification', 'policy_violation')),
    CHECK (outcome != 'policy_violation' OR length(trim(rationale)) > 0)
);
CREATE INDEX IF NOT EXISTS decisions_by_report ON decisions (report_id);
PRAGMA user_version = 5;
"""

TRANSITIONS = {
    "pending": {"running", "cancelled"},
    "running": {"awaiting_ack", "retry_wait", "failed", "timed_out", "cancelled"},
    "retry_wait": {"running", "cancelled"},
    "awaiting_ack": {"succeeded"},
}


@dataclass(frozen=True)
class Job:
    job_id: str
    correlation_id: str
    submission_id: str
    submission_hash: str
    analyzer_id: str
    analyzer_version: str
    config_hash: str
    assignment: Assignment
    policy: RetryPolicy
    status: str
    attempt_no: int
    created_at: float
    updated_at: float
    next_run: float = 0
    error_code: str | None = None

    @property
    def unfinished(self) -> bool:
        return self.status in TRANSITIONS

    def public(self) -> dict:
        return {key: value for key, value in vars(self).items() if key not in ("assignment", "policy")}


def encode(data: dict) -> str:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False)


def read_job(row: sqlite3.Row) -> Job:
    fields = dict(row)
    del fields["idempotency_key"]
    assignment = json.loads(fields["assignment"])
    assignment["requirements"] = tuple(assignment["requirements"])
    fields["assignment"] = Assignment(**assignment)
    fields["policy"] = RetryPolicy(**json.loads(fields["policy"]))
    return Job(**fields)


class Journal:
    def __init__(self, path: Path) -> None:
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA foreign_keys = ON")
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            tables = self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone()
            if version not in (4, 5) and (version or tables):
                raise StateError("Нужна новая база или база ЛР 4.", "db")
            if version in (0, 4):
                schema = (SCHEMA if version == 0 else "") + REVIEW_SCHEMA
                self.db.executescript("BEGIN IMMEDIATE;\n" + schema + "\nCOMMIT;")
        except (sqlite3.Error, StateError):
            self.close()
            raise

    def close(self) -> None:
        self.db.close()

    def get(self, submission_id: str) -> Submission | None:
        row = self.db.execute("SELECT data FROM submissions WHERE submission_id=?", (submission_id,)).fetchone()
        return parse_submission(row["data"]) if row else None

    def add(self, submission: Submission) -> None:
        data = asdict(submission)
        data["timestamp"] = submission.timestamp.isoformat()
        try:
            with self.db:
                self.db.execute("INSERT INTO submissions VALUES (?, ?)", (submission.submission_id, encode(data)))
        except sqlite3.IntegrityError as error:
            raise ConflictError("Идентификатор уже занят.", "submission_id") from error

    def all(self) -> tuple[Submission, ...]:
        rows = self.db.execute("SELECT data FROM submissions ORDER BY rowid")
        return tuple(parse_submission(row["data"]) for row in rows)

    def __len__(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM submissions").fetchone()[0]

    def by_key(self, key: str) -> Job | None:
        row = self.db.execute("SELECT * FROM jobs WHERE idempotency_key=?", (key,)).fetchone()
        return read_job(row) if row else None

    def job(self, job_id: str) -> Job:
        row = self.db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if row is None:
            raise NotFoundError("Задание не найдено.", "job_id")
        return read_job(row)

    def pending(self) -> list[Job]:
        query = """
            SELECT * FROM jobs WHERE status IN ('pending','running','retry_wait','awaiting_ack')
            ORDER BY rowid
        """
        return [read_job(row) for row in self.db.execute(query)]

    def enqueue(self, submission: Submission, assignment: Assignment, name: str, version: str,
                policy: RetryPolicy, key: str, correlation_id: str) -> Job:
        if not key.strip():
            raise SchemaError("Нужен непустой ключ.", "idempotency_key")
        config = encode({"assignment": asdict(assignment), "version": version})
        digest = sha256(config.encode()).hexdigest()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            existing = self.by_key(key)
            if existing:
                if (existing.submission_hash, existing.analyzer_id, existing.config_hash) != (
                    submission.content_hash, name, digest
                ):
                    raise ConflictError("Ключ связан с другим запросом.", "idempotency_key")
                return existing
            stamp = time()
            job = Job(uuid4().hex, correlation_id, submission.submission_id, submission.content_hash,
                      name, version, digest, assignment, policy, "pending", 0, stamp, stamp)
            self.db.execute("""
                INSERT INTO jobs VALUES (
                    :job_id, :correlation_id, :key, :submission_id, :submission_hash,
                    :analyzer_id, :analyzer_version, :config_hash, :assignment, :policy,
                    :status, :attempt_no, :created_at, :updated_at, :next_run, :error_code
                )
            """, {**job.public(), "key": key, "assignment": encode(asdict(assignment)), "policy": encode(asdict(policy))})
            self._event(job, 0)
            return job

    def _event(self, job: Job, duration: float) -> None:
        self.db.execute("""
            INSERT INTO events (job_id, attempt_no, status, created_at, duration_ms, error_code)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (job.job_id, job.attempt_no, job.status, job.updated_at, round(duration, 3), job.error_code))

    def _move(self, old: Job, status: str, error: str | None = None, delay: float = 0) -> Job:
        if status not in TRANSITIONS.get(old.status, ()):
            raise StateError("Недопустимый переход.", "status")
        stamp = time()
        number = old.attempt_no + int(status == "running")
        if number > old.policy.max_attempts:
            raise StateError("Исчерпан лимит попыток.", "attempt_no")
        job = replace(old, status=status, attempt_no=number, updated_at=stamp, error_code=error,
                      next_run=stamp + delay if status == "retry_wait" else 0)
        changed = self.db.execute("""
            UPDATE jobs SET status=?, attempt_no=?, updated_at=?, next_run=?, error_code=?
            WHERE job_id=? AND status=? AND attempt_no=?
        """, (status, number, stamp, job.next_run, error, old.job_id, old.status, old.attempt_no))
        if changed.rowcount != 1:
            raise StateError("Состояние задания изменилось.", "status")
        elapsed = max(0, stamp - old.updated_at) * 1000 if old.status == "running" else 0
        self._event(job, elapsed)
        return job

    def start(self, job: Job) -> Job:
        with self.db:
            return self._move(job, "running")

    def fail(self, job: Job, code: str, delay: float | None = None) -> Job:
        with self.db:
            if delay is not None and job.attempt_no < job.policy.max_attempts:
                return self._move(job, "retry_wait", code, delay)
            return self._move(job, "timed_out" if code == "timeout" else "failed", code)

    def cancel(self, job: Job) -> Job:
        with self.db:
            return self._move(job, "cancelled")

    def save(self, job: Job, report: AnalysisReport) -> Job:
        submission = self.get(job.submission_id)
        if submission is None or submission.content_hash != job.submission_hash:
            raise StateError("Версия сдачи изменилась.", "submission_id")
        validate_report(report, submission, job.analyzer_id, job.analyzer_version)
        raw = encode(report.to_dict())
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            saved = self.db.execute("SELECT data FROM reports WHERE job_id=?", (job.job_id,)).fetchone()
            if saved:
                if saved["data"] != raw:
                    raise ConflictError("Итоговый отчёт уже сохранён.", "report")
                return self.job(job.job_id)
            waiting = self._move(job, "awaiting_ack")
            self.db.execute("INSERT INTO reports VALUES (?, ?, ?, ?)",
                            (uuid4().hex, job.job_id, job.attempt_no, raw))
            return waiting

    def acknowledge(self, job: Job) -> Job:
        with self.db:
            current = self.job(job.job_id)
            if current.status == "succeeded":
                return current
            return self._move(current, "succeeded")

    def report(self, job: Job) -> dict:
        row = self.db.execute("SELECT * FROM reports WHERE job_id=?", (job.job_id,)).fetchone()
        if row is None or job.status != "succeeded":
            raise StateError("У задания нет подтверждённого отчёта.", "status")
        return {"report_id": row["report_id"], "job_id": job.job_id, "config_hash": job.config_hash,
                **json.loads(row["data"])}

    def diagnostics(self) -> dict:
        # в журнал попадают только технические поля, без параметров запроса и текстов исключений
        with self.db:
            self.db.execute("BEGIN")
            jobs = self.db.execute("SELECT status, attempt_no FROM jobs").fetchall()
            events = self.db.execute("""
                SELECT j.correlation_id, e.job_id, e.attempt_no, e.status, e.duration_ms,
                       e.error_code, j.analyzer_version, e.created_at
                FROM events e JOIN jobs j USING (job_id) ORDER BY e.event_id
            """).fetchall()
        return {
            "summary": {
                "jobs": len(jobs),
                "statuses": dict(Counter(row["status"] for row in jobs)),
                "duration_ms": round(sum(row["duration_ms"] for row in events), 3),
                "retries": sum(max(0, row["attempt_no"] - 1) for row in jobs),
            },
            "events": [dict(row) for row in events],
        }


@contextmanager
def open_journal(path: Path, *, worker: bool = False) -> Iterator[Journal]:
    with closing(Journal(path)) as journal:
        if not worker:
            yield journal
            return
        # отдельная блокировка SQLite освобождается системой и при аварийном выходе
        with closing(sqlite3.connect(f"{path}.lock", timeout=0)) as lock:
            try:
                lock.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as error:
                if error.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                    raise
                raise StateError("Другой процесс уже выполняет пакет.", "db") from error
            yield journal
