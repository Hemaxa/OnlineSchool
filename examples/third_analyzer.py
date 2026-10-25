"""Пример для защиты: третий анализатор без правки AnalysisService."""

import json
from pathlib import Path

from online_school.analysis import AnalysisService
from online_school.config import create_analyzer_registry
from online_school.contracts import AnalysisContext
from online_school.intake import IntakeService, import_submissions
from online_school.models import AnalysisReport, RubricFeedback, Submission
from online_school.parsing import parse_assignments
from online_school.repositories import InMemoryAssignmentRepository, InMemorySubmissionRepository
from online_school.sources import JsonlSource


class AIDeclarationAnalyzer:
    # Наследование от Analyzer не нужно: достаточно метода с нужной сигнатурой.
    def analyze(self, submission: Submission, context: AnalysisContext) -> AnalysisReport:
        declaration = submission.ai_declaration
        if declaration.used and not declaration.description.strip():
            message = "ИИ использован, но описание помощи отсутствует."
        elif declaration.used:
            message = "Использование ИИ задекларировано, описание помощи заполнено."
        else:
            message = "По декларации ИИ не использовался."
        return AnalysisReport(
            submission_id=submission.submission_id,
            analyzer_id="ai_declaration",
            analyzer_version="1.0.0",
            rubric_feedback=(RubricFeedback("ai_declaration", message),),
        )


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    assignments = InMemoryAssignmentRepository(
        parse_assignments((root / "data/assignments.json").read_text(encoding="utf-8"))
    )
    submissions = InMemorySubmissionRepository()
    intake = IntakeService(submissions, assignments)
    with JsonlSource(root / "data/submissions.jsonl") as source:
        import_submissions(source, intake)

    registry = create_analyzer_registry()
    registry["ai_declaration"] = AIDeclarationAnalyzer
    service = AnalysisService(submissions, assignments, registry)
    reports = [service.analyze(item, "ai_declaration").to_dict() for item in submissions.all()]
    print(json.dumps(reports, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
