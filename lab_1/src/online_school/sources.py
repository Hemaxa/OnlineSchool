# описание источников получения строк
# оба источника выдают строки JSONL, разбор выполняется общим валидатором

from collections.abc import Iterable, Iterator
from pathlib import Path
from types import TracebackType
from typing import TextIO


class InMemorySource:
    def __init__(self, lines: Iterable[str]) -> None:
        self._lines = tuple(lines)

    def __iter__(self) -> Iterator[str]:
        return iter(self._lines)

# работает с файлом и управляет его жизненным циклом
class JsonlSource:
    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        self._file: TextIO | None = None

    @property
    def closed(self) -> bool:
        return self._file is None or self._file.closed

    def __enter__(self) -> "JsonlSource":
        if not self.closed:
            raise RuntimeError("Источник уже открыт.")
        self._file = self._path.open(encoding="utf-8")
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._file is not None:
            self._file.close()

    def __iter__(self) -> Iterator[str]:
        if self._file is None or self._file.closed:
            raise RuntimeError("Откройте JsonlSource через with.")
        return iter(self._file)
