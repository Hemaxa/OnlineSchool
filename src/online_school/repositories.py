# хранилище задач в памяти, при завершении программы данные исчезают
# объединяет несколько сдач Submission
# копию объектов сдачи не создает

from collections.abc import Iterable

from online_school.errors import ConflictError
from online_school.models import Assignment, Submission

# хранилище всех сдач
class InMemorySubmissionRepository:
    # стандартные методы
    def __init__(self) -> None:
        self._items: dict[str, Submission] = {}

    def get(self, submission_id: str) -> Submission | None:
        return self._items.get(submission_id)

    def add(self, submission: Submission) -> None:
        # дополнительная защита от случайной перезаписи через репозиторий
        if submission.submission_id in self._items:
            raise ConflictError("Идентификатор уже занят.", "submission_id")
        self._items[submission.submission_id] = submission

    def all(self) -> tuple[Submission, ...]:
        return tuple(self._items.values())

    def __len__(self) -> int:
        return len(self._items)

# хранилище всех заданий
class InMemoryAssignmentRepository:
    def __init__(self, assignments: Iterable[Assignment]) -> None:
        self._items = {item.assignment_id: item for item in assignments}

    def get(self, assignment_id: str) -> Assignment | None:
        return self._items.get(assignment_id)
