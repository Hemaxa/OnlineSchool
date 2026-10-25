"""Сервис знает контракт анализатора, но не его конкретный класс."""

from online_school.contracts import (
    AnalysisContext, AnalyzerFactory, AssignmentLookup, SubmissionRepository,
)
from online_school.errors import AnalysisError
from online_school.models import AnalysisReport, Submission


class AnalysisService:
    def __init__(
        self,
        submissions: SubmissionRepository,
        assignments: AssignmentLookup,
        factories: dict[str, AnalyzerFactory],
    ) -> None:
        self._submissions = submissions
        self._assignments = assignments
        self._factories = factories.copy()

    def analyze(self, submission: Submission, analyzer_id: str) -> AnalysisReport:
        factory = self._factories.get(analyzer_id)
        if factory is None:
            raise AnalysisError(f"Неизвестный анализатор: {analyzer_id}.", "analyzer_id")
        assignment = self._assignments.get(submission.assignment_id)
        if assignment is None:
            raise AnalysisError("Не найдены требования задания.", "assignment_id")
        context = AnalysisContext(assignment, self._submissions)
        try:
            analyzer = factory()
            return analyzer.analyze(submission, context)
        except Exception as error:
            # Ошибка конкретного плагина становится понятной доменной ошибкой.
            raise AnalysisError(f"Анализатор {analyzer_id}: {error}", "analyzer_id") from error
