# ленивый конвейер читает и проверяет одну запись перед извлечением её признаков

from collections.abc import Iterable, Iterator
from online_school.errors import SchoolError
from online_school.features import FeatureBuilder
from online_school.intake import IntakeService
from online_school.models import Assignment
from online_school.repositories import InMemoryAssignmentRepository, InMemorySubmissionRepository
from online_school.similarity_models import IndexedSubmission


def iter_features(
    lines: Iterable[str], assignments: tuple[Assignment, ...],
    errors: list[dict[str, object]], builder: FeatureBuilder | None = None,
) -> Iterator[IndexedSubmission]:
    lookup = InMemoryAssignmentRepository(assignments)
    service = IntakeService(InMemorySubmissionRepository(), lookup)
    extractor = builder if builder is not None else FeatureBuilder()
    for number, raw in enumerate(lines, 1):
        try:
            result = service.accept(raw)
        except SchoolError as error:
            errors.append({'line': number, **error.to_dict()})
            continue
        if not result.duplicate:
            assignment = lookup.get(result.submission.assignment_id)
            yield extractor.build(result.submission, assignment.template_code)
