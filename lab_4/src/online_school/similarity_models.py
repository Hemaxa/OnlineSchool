# признаки исходного кода из второй лабораторной

from collections.abc import Mapping
from types import MappingProxyType
from dataclasses import dataclass
from online_school.models import Submission


# диапазон и цитата всегда относятся к неизменённому исходному коду
@dataclass(frozen=True)
class SourceSpan:
    start_line: int
    end_line: int
    quote: str


@dataclass(frozen=True)
class CodeFeatures:
    values: Mapping[str, SourceSpan]
    template: tuple[SourceSpan, ...] = ()
    error: str | None = None

    def __post_init__(self) -> None:
        # общий кэш признаков не должен позволять менять чужой результат
        object.__setattr__(self, 'values', MappingProxyType(dict(self.values)))


@dataclass(frozen=True)
class IndexedSubmission:
    submission: Submission
    token: CodeFeatures
    ast: CodeFeatures
