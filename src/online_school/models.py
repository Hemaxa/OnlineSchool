"""Модели хранят данные; чтение файлов и вывод находятся в других модулях."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
import json


@dataclass(frozen=True)
class AIDeclaration:
    used: bool
    description: str


@dataclass(frozen=True)
class Submission:
    submission_id: str
    student_id: str
    assignment_id: str
    timestamp: datetime
    text: str
    code: str
    ai_declaration: AIDeclaration

    @property
    def content_hash(self) -> str:
        """Порядок JSON-полей и запись одного момента в разных зонах не важны."""
        payload = asdict(self)
        payload["timestamp"] = self.timestamp.astimezone(timezone.utc).isoformat()
        canonical_json = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        return sha256(canonical_json.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Assignment:
    assignment_id: str
    title: str
    requirements: tuple[str, ...]
    template_text: str
    template_code: str


@dataclass(frozen=True)
class Acceptance:
    submission: Submission
    duplicate: bool


@dataclass
class ImportReport:
    accepted: int = 0
    duplicate: int = 0
    errors: list[dict[str, object]] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class RubricFeedback:
    criterion: str
    message: str
    score: float | None = None


@dataclass(frozen=True)
class Evidence:
    source: str  # "text" или "code".
    start_line: int
    end_line: int
    quote: str


@dataclass(frozen=True)
class AnalysisReport:
    submission_id: str
    analyzer_id: str
    analyzer_version: str
    rubric_feedback: tuple[RubricFeedback, ...]
    similarity: float | None = None
    evidence: tuple[Evidence, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return asdict(self)
