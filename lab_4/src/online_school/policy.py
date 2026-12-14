# задержка после неудачи задаётся в секундах, первая попытка входит в лимит

from collections.abc import Callable
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
import random

from online_school.errors import SchemaError
from online_school.parsing import parse_json


class TransientError(Exception):
    pass


class PermanentError(Exception):
    pass


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    backoff: float = 0.1
    jitter: float = 0.05
    timeout: float = 10

    def __post_init__(self) -> None:
        if type(self.max_attempts) is not int or not 1 <= self.max_attempts <= 10:
            raise SchemaError("Нужно от 1 до 10 попыток.", "max_attempts")
        for field in ("backoff", "jitter", "timeout"):
            value = getattr(self, field)
            if type(value) not in (int, float) or not 0 <= value <= 3600 or not isfinite(value):
                raise SchemaError("Нужно конечное число секунд от 0 до 3600.", field)
        if self.timeout == 0:
            raise SchemaError("Тайм-аут должен быть положительным.", "timeout")

    def delay(self, attempt_no: int, sample: Callable[[], float] = random.random) -> float:
        return self.backoff * 2 ** (attempt_no - 1) + self.jitter * sample()

    @classmethod
    def load(cls, path: Path | None) -> "RetryPolicy":
        if path is None:
            return cls()
        data = parse_json(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or set(data) - set(cls.__dataclass_fields__):
            raise SchemaError("Некорректная конфигурация повторов.", "config")
        return cls(**data)
