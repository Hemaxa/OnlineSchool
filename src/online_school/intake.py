"""Приём одной сдачи и импорт, продолжающийся после ошибок строк."""

from collections.abc import Iterable

from online_school.errors import ConflictError, SchemaError, SchoolError
from online_school.models import Acceptance, ImportReport
from online_school.parsing import parse_submission
from online_school.repositories import InMemoryAssignmentRepository, InMemorySubmissionRepository


class IntakeService:
    def __init__(
        self,
        submissions: InMemorySubmissionRepository,
        assignments: InMemoryAssignmentRepository,
    ) -> None:
        self._submissions = submissions
        self._assignments = assignments

    def accept(self, raw_json: str) -> Acceptance:
        submission = parse_submission(raw_json)
        if self._assignments.get(submission.assignment_id) is None:
            raise SchemaError("Такое задание не найдено.", "assignment_id")
        existing = self._submissions.get(submission.submission_id)
        if existing is not None:
            if existing.content_hash == submission.content_hash:
                return Acceptance(existing, duplicate=True)
            raise ConflictError("Сдача с этим submission_id уже содержит другие данные.", "submission_id")
        self._submissions.add(submission)
        return Acceptance(submission, duplicate=False)


def import_submissions(source: Iterable[str], service: IntakeService) -> ImportReport:
    report = ImportReport()
    for line_number, raw_json in enumerate(source, start=1):
        try:
            result = service.accept(raw_json)
        except SchoolError as error:
            report.errors.append({"line": line_number, **error.to_dict()})
            continue
        if result.duplicate:
            report.duplicate += 1
        else:
            report.accepted += 1
    return report
