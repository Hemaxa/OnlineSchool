"""Ошибки, которые можно показать пользователю без traceback."""


class SchoolError(Exception):
    code: str = "school_error"

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.field = field

    def to_dict(self) -> dict[str, str | None]:
        return {"code": self.code, "field": self.field, "message": self.message}


class FormatError(SchoolError):
    code = "invalid_json"


class SchemaError(SchoolError):
    code = "schema_error"


class ConflictError(SchoolError):
    code = "conflict"


class AnalysisError(SchoolError):
    code = "analyzer_error"
