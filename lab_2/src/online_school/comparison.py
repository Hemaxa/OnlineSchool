# сравнение вынесено из чтения, хранения и командной строки

from collections.abc import Iterable, Iterator
from online_school.errors import AnalysisError
from online_school.similarity_models import IndexedSubmission, PairEvidence, PairReport

METHODS = ('token', 'ast')


def compare_pair(
    left: IndexedSubmission, right: IndexedSubmission, method: str,
    config_hash: str, threshold: float | None = None,
) -> PairReport:
    if method not in METHODS:
        raise AnalysisError('Неизвестный метод.', 'method')
    if threshold is not None and not 0 <= threshold <= 1:
        raise AnalysisError('Порог должен быть от 0 до 1.', 'threshold')
    if left.submission.submission_id == right.submission.submission_id:
        raise AnalysisError('Нельзя сравнить сдачу с самой собой.', 'submission_id')
    if left.submission.assignment_id != right.submission.assignment_id:
        raise AnalysisError('Сравниваются только сдачи одного задания.', 'assignment_id')
    if left.submission.student_id == right.submission.student_id:
        raise AnalysisError('Повторные версии студента исключены из межстуденческих пар.', 'student_id')
    a, b = getattr(left, method), getattr(right, method)
    diagnostics = tuple(error for error in (a.error, b.error) if error)
    union = a.values.keys() | b.values.keys()
    shared = a.values.keys() & b.values.keys()
    score = None if diagnostics or not union else len(shared) / len(union)
    # ограничение цитат не влияет на score и явно отражено в документации
    evidence = tuple(PairEvidence(key, a.values[key], b.values[key]) for key in sorted(shared)[:10])
    return PairReport(
        left.submission.submission_id, right.submission.submission_id, method,
        score, 'insufficient_data' if score is None else 'ok',
        None if score is None or threshold is None else score >= threshold,
        evidence, a.template, b.template, diagnostics, config_hash, threshold=threshold,
    )


def eligible_pairs(index: Iterable[IndexedSubmission]) -> Iterator[tuple[IndexedSubmission, IndexedSubmission]]:
    items = tuple(index)
    for i, left in enumerate(items):
        for right in items[i + 1:]:
            if (left.submission.assignment_id == right.submission.assignment_id
                    and left.submission.student_id != right.submission.student_id
                    and left.submission.submission_id != right.submission.submission_id):
                yield left, right


def top_candidates(
    index: Iterable[IndexedSubmission], submission_id: str, method: str,
    config_hash: str, k: int = 5, threshold: float | None = None,
) -> list[PairReport]:
    if method not in METHODS or k < 1:
        raise AnalysisError('Проверьте метод и положительный top-k.', 'method')
    items = tuple(index)
    query = next((item for item in items if item.submission.submission_id == submission_id), None)
    if query is None:
        raise AnalysisError('Сдача не найдена.', 'submission_id')
    reports = []
    for other in items:
        if (other.submission.submission_id != submission_id
                and other.submission.assignment_id == query.submission.assignment_id
                and other.submission.student_id != query.submission.student_id):
            reports.append(compare_pair(query, other, method, config_hash, threshold))
    reports.sort(key=lambda item: (item.score is None, -(item.score or 0), item.right_id))
    return reports[:k]
