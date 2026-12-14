# история решений преподавателя хранится отдельно от автоматического отчёта

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from uuid import uuid4

from online_school.errors import NotFoundError, SchemaError
from online_school.journal import Job, Journal


OUTCOMES = ("no_issue", "needs_clarification", "policy_violation")


@dataclass(frozen=True)
class TeacherDecision:
    decision_id: str
    report_id: str
    teacher_id: str
    outcome: str
    rationale: str
    created_at: str
    feedback: str


def decide(store: Journal, job: Job, teacher_id: str, outcome: str,
           rationale: str = "", feedback: str = "") -> TeacherDecision:
    if not teacher_id.strip():
        raise SchemaError("Укажите преподавателя.", "teacher_id")
    if outcome not in OUTCOMES:
        raise SchemaError("Неизвестный результат разбора.", "outcome")
    if outcome == "policy_violation" and not rationale.strip():
        raise SchemaError("Нужно письменное обоснование преподавателя.", "rationale")
    report = store.report(job)
    decision = TeacherDecision(
        uuid4().hex, report["report_id"], teacher_id, outcome, rationale,
        datetime.now(timezone.utc).isoformat(), feedback,
    )
    with store.db:
        store.db.execute("""
            INSERT INTO decisions (decision_id, report_id, teacher_id, outcome, rationale, created_at, feedback)
            VALUES (:decision_id, :report_id, :teacher_id, :outcome, :rationale, :created_at, :feedback)
        """, asdict(decision))
    return decision


def history(store: Journal, job: Job) -> list[dict]:
    report_id = store.report(job)["report_id"]
    rows = store.db.execute("SELECT * FROM decisions WHERE report_id=? ORDER BY rowid", (report_id,))
    return [dict(row) for row in rows]


def student_view(store: Journal, job: Job, student_id: str) -> dict:
    submission = store.get(job.submission_id)
    if submission is None or submission.student_id != student_id:
        raise NotFoundError("Работа не найдена.", "submission_id")
    report = store.report(job)
    # преподаватель явно задаёт разрешённый комментарий, обоснование остаётся в истории
    row = store.db.execute("""
        SELECT outcome, feedback, created_at FROM decisions
        WHERE report_id=? ORDER BY rowid DESC LIMIT 1
    """, (report["report_id"],)).fetchone()
    return {"report": report, "decision": dict(row) if row else None}
