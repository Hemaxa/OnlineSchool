# общая структура ошибок

class SchoolError(Exception):
    code: str = "school_error"

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.field = field

    # дополнительные атрибуты для структурированного вывода
    def to_dict(self) -> dict[str, str | None]:
        return {"code": self.code, "field": self.field, "message": self.message}


# строку не удалось разобрать как JSON
class FormatError(SchoolError):
    code = "invalid_json"


# структура данных не соответствует схеме
class SchemaError(SchoolError):
    code = "schema_error"


# существующий ID связан с другими данными
class ConflictError(SchoolError):
    code = "conflict"


class QueueFullError(SchoolError):
    code = "queue_full"


class NotFoundError(SchoolError):
    code = "not_found"


class StateError(SchoolError):
    code = "invalid_state"
