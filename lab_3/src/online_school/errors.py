# общая структура ошибок

class SchoolError(Exception):
    code: str = "school_error"

    # принимает сообщение и необязательное название поля:
    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.field = field

    # дополнительные атрибуты для структурированного вывода
    def to_dict(self) -> dict[str, str | None]:
        return {"code": self.code, "field": self.field, "message": self.message}

# подклассы конкретных ошибок (разновидности SchoolError)
# исходную строку нельзя разобрать как допустимый
class FormatError(SchoolError):
    code = "invalid_json"

# json разобран, но данные нарушают правила
class SchemaError(SchoolError):
    code = "schema_error"

# существующий ID связан с другими данными
class ConflictError(SchoolError):
    code = "conflict"

# неизвестный анализатор или сбой при его запуске
class AnalysisError(SchoolError):
    code = "analyzer_error"


class QueueFullError(SchoolError):
    code = "queue_full"


class NotFoundError(SchoolError):
    code = "not_found"


class StateError(SchoolError):
    code = "invalid_state"
