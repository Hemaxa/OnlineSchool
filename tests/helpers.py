"""Небольшие вымышленные данные: каждый вызов возвращает новый словарь."""

from online_school.intake import IntakeService
from online_school.models import Assignment
from online_school.repositories import InMemoryAssignmentRepository, InMemorySubmissionRepository


def submission_data() -> dict[str, object]:
    return {
        "submission_id": "sub-001",
        "student_id": "student-001",
        "assignment_id": "python-1",
        "timestamp": "2026-10-25T18:00:00+03:00",
        "text": "Моё решение\n\nЯ использовал список.",
        "code": "# Разрешённый шаблон\n\nnumbers = [1, 2, 3]\nprint(sum(numbers))\n",
        "ai_declaration": {"used": False, "description": ""},
    }


def assignment() -> Assignment:
    return Assignment(
        assignment_id="python-1",
        title="Сумма чисел",
        requirements=("Найти сумму элементов списка.", "Описать решение."),
        template_text="",
        template_code="# Разрешённый шаблон\n\nnumbers = [1, 2, 3]\n",
    )


def intake() -> tuple[IntakeService, InMemorySubmissionRepository]:
    repository = InMemorySubmissionRepository()
    return IntakeService(repository, InMemoryAssignmentRepository([assignment()])), repository
