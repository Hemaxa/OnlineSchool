# контракты Protocol задают сигнатуры методов без общего базового класса

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol

from online_school.models import AnalysisReport, Assignment, Submission


class SubmissionRepository(Protocol):
    def get(self, submission_id: str) -> Submission | None: ...

    def add(self, submission: Submission) -> None: ...

    def all(self) -> tuple[Submission, ...]: ...

    def __len__(self) -> int: ...


class AssignmentLookup(Protocol):
    def get(self, assignment_id: str) -> Assignment | None: ...


class SubmissionSource(Protocol):
    def __iter__(self) -> Iterator[str]: ...


@dataclass(frozen=True)
class AnalysisContext:
    assignment: Assignment
    submissions: SubmissionRepository
    attempt_no: int = 1


class Analyzer(Protocol):
    def analyze(self, submission: Submission, context: AnalysisContext) -> AnalysisReport: ...
