# готовый снимок появляется по целевому пути только после проверки

from contextlib import closing
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from online_school.errors import ConflictError, StateError


def copy_database(source: Path, target: Path) -> None:
    if target.exists():
        raise ConflictError("Укажите новый файл назначения.", "target")
    with TemporaryDirectory(dir=target.parent) as directory:
        snapshot = Path(directory) / "snapshot.sqlite3"
        uri = source.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as original, closing(sqlite3.connect(snapshot)) as copy:
            original.backup(copy)
            version = copy.execute("PRAGMA user_version").fetchone()[0]
            tables = {row[0] for row in copy.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            required = {"submissions", "jobs", "events", "reports", "decisions"}
            if version != 5 or not required.issubset(tables):
                raise StateError("Нужна база релиза 1.0.", "source")
            if copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise StateError("Проверка целостности не пройдена.", "source")
            if copy.execute("PRAGMA foreign_key_check").fetchone():
                raise StateError("Нарушена связь между таблицами.", "source")
        try:
            os.link(snapshot, target)
        except FileExistsError as error:
            raise ConflictError("Файл назначения уже существует.", "target") from error
