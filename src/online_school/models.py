# модели только хранят данные, а чтение файлов и вывод находятся в других модулях

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
import json

# сведения об использовании ИИ
@dataclass(frozen=True)
class AIDeclaration:
    used: bool
    description: str

# данные об одной сдаче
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
        # порядок JSON-полей и запись одного момента в разных зонах не важны
        payload = asdict(self) # словарь из полей Submission
        payload["timestamp"] = self.timestamp.astimezone(timezone.utc).isoformat()
        canonical_json = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        return sha256(canonical_json.encode("utf-8")).hexdigest() # вычисление SHA-256 строки для всего Submission

# условия задания и разрешенные шаблоны его выполнения
@dataclass(frozen=True)
class Assignment:
    assignment_id: str
    title: str
    requirements: tuple[str, ...] # кортеж не позволяет менять состав требований
    template_text: str
    template_code: str

# принятая сдача и признак дубликата
@dataclass(frozen=True)
class Acceptance:
    submission: Submission
    duplicate: bool

# ответы и ошибки отдельных строк
@dataclass
class ImportReport:
    accepted: int = 0
    duplicate: int = 0
    errors: list[dict[str, object]] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

# пояснения по одному критерию оценивания
@dataclass(frozen=True)
class RubricFeedback:
    criterion: str
    message: str
    score: float | None = None

# исходный фрагмент, в котором найдено совпадение
@dataclass(frozen=True)
class Evidence:
    source: str  # text или code
    start_line: int
    end_line: int
    quote: str

# результаты одного анализатора для одной сдачи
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
