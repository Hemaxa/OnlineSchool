# модели признаков, парного сравнения и версии конфигурации

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from online_school.models import Assignment, Submission


# диапазон и цитата всегда относятся к неизменённому исходному коду
@dataclass(frozen=True)
class SourceSpan:
    start_line: int
    end_line: int
    quote: str


@dataclass(frozen=True)
class CodeFeatures:
    values: dict[str, SourceSpan]
    template: tuple[SourceSpan, ...] = ()
    error: str | None = None


@dataclass(frozen=True)
class IndexedSubmission:
    submission: Submission
    token: CodeFeatures
    ast: CodeFeatures


@dataclass(frozen=True)
class PairEvidence:
    feature: str
    left: SourceSpan
    right: SourceSpan


@dataclass(frozen=True)
class PairReport:
    left_id: str
    right_id: str
    method: str
    score: float | None
    status: str
    review_required: bool | None
    evidence: tuple[PairEvidence, ...]
    template_left: tuple[SourceSpan, ...]
    template_right: tuple[SourceSpan, ...]
    diagnostics: tuple[str, ...]
    config_hash: str
    analyzer_version: str = '2.0.0'
    explanation: str = 'Сходство требует ручного разбора и не доказывает нарушение; разрешённый шаблон исключён.'

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


# изменение шаблона меняет версию конфигурации даже при прежних идентификаторах
def configuration_hash(assignments: tuple[Assignment, ...]) -> str:
    payload = {
        'version': '2.0.0', 'token_ngram': 3,
        'template_policy': 'exact_nonempty_lines',
        'ast_policy': 'lexical_first_names_statement_subtrees',
        'assignments': [asdict(item) for item in sorted(assignments, key=lambda item: item.assignment_id)],
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return sha256(raw.encode('utf-8')).hexdigest()
