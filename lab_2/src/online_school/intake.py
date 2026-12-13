# отвечает за прием одной сдачи и импорт, продолжающийся после ошибок строк

from online_school.contracts import AssignmentLookup, SubmissionRepository, SubmissionSource
from online_school.errors import ConflictError, SchemaError, SchoolError
from online_school.models import Acceptance, ImportReport
from online_school.parsing import parse_submission


class IntakeService:
    def __init__(
        self,
        submissions: SubmissionRepository,
        assignments: AssignmentLookup,
    ) -> None:
        self._submissions = submissions
        self._assignments = assignments

    def accept(self, raw_json: str) -> Acceptance:
        submission = parse_submission(raw_json)
        if self._assignments.get(submission.assignment_id) is None:
            raise SchemaError("Такое задание не найдено.", "assignment_id")
        existing = self._submissions.get(submission.submission_id)
        if existing is not None:
            # при одинаковом содержимом возвращаем ранее принятый объект
            if existing.content_hash == submission.content_hash:
                return Acceptance(existing, duplicate=True)
            # при другом содержимом запрещаем перезапись занятого идентификатора
            raise ConflictError("Сдача с этим submission_id уже содержит другие данные.", "submission_id")
        self._submissions.add(submission)
        # возвращаем результат сохранения новой сдачи
        return Acceptance(submission, duplicate=False)

# проверка всех строк
def import_submissions(source: SubmissionSource, service: IntakeService) -> ImportReport:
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
    return report # возвращает итоговые результаты проверки
