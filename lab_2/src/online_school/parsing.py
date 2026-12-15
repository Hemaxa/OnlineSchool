# проверка формата JSON и полей сдачи до сохранения

from datetime import datetime, timezone
import json

from online_school.errors import FormatError, SchemaError
from online_school.models import AIDeclaration, Assignment, Submission


# стандартный парсер Python по умолчанию пропускает NaN
def _reject_constant(value: str) -> None:
    raise FormatError(f"Недопустимая JSON-константа: {value}.")


def parse_json(raw_json: str) -> object:
    try:
        return json.loads(raw_json, parse_constant=_reject_constant)
    except json.JSONDecodeError as error:
        raise FormatError(f"Некорректный JSON: {error.msg} (позиция {error.pos}).") from error
    except (ValueError, RecursionError) as error:
        raise FormatError("Число или глубина вложенности превышает предел парсера JSON.") from error


def _check_utf8(value: str, field_name: str) -> None:
    # одиночный суррогат из JSON нельзя сохранить в SQLite или включить в хеш
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise SchemaError("Строка содержит недопустимый символ Unicode.", field_name) from error


# проверка структуры словаря
def _object(value: object, fields: set[str], field_name: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise SchemaError("Ожидается JSON-объект.", field_name)
    if not all(isinstance(key, str) for key in value):
        raise SchemaError("Имена полей должны быть строками.", field_name)
    unknown = set(value) - fields
    if unknown:
        name = sorted(unknown)[0]
        _check_utf8(name, field_name or "submission")
        raise SchemaError("Неизвестное поле.", f"{field_name}.{name}" if field_name else name)
    missing = fields - set(value)
    if missing:
        name = sorted(missing)[0]
        raise SchemaError("Обязательное поле отсутствует.", f"{field_name}.{name}" if field_name else name)
    return value


# проверка строкового значения
def _string(value: object, field_name: str, *, nonempty: bool = False) -> str:
    if not isinstance(value, str):
        raise SchemaError("Ожидается строка.", field_name)
    _check_utf8(value, field_name)
    if nonempty and not value.strip():
        raise SchemaError("Строка не должна быть пустой.", field_name)
    return value


def validate_submission(value: object) -> Submission:
    # проверяем поля и собираем новый объект без изменения исходного словаря
    data = _object(value, {
        "submission_id", "student_id", "assignment_id", "timestamp",
        "text", "code", "ai_declaration",
    }, "")
    submission_id = _string(data["submission_id"], "submission_id", nonempty=True)
    student_id = _string(data["student_id"], "student_id", nonempty=True)
    assignment_id = _string(data["assignment_id"], "assignment_id", nonempty=True)
    timestamp_text = _string(data["timestamp"], "timestamp", nonempty=True)
    try:
        timestamp = datetime.fromisoformat(timestamp_text)
    except ValueError as error:
        raise SchemaError("Ожидается дата ISO 8601, например 2026-10-25T18:00:00+03:00.", "timestamp") from error
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise SchemaError("Укажите временную зону: Z или смещение, например +03:00.", "timestamp")

    # хеш использует время в UTC, исходное смещение остаётся в сдаче
    try:
        timestamp.astimezone(timezone.utc)
    except OverflowError as error:
        raise SchemaError("Дата выходит за допустимые границы при переводе в UTC.", "timestamp") from error

    text = _string(data["text"], "text")
    code = _string(data["code"], "code")
    declaration = _object(data["ai_declaration"], {"used", "description"}, "ai_declaration")
    if not isinstance(declaration["used"], bool):
        raise SchemaError("Ожидается true или false.", "ai_declaration.used")
    description = _string(
        declaration["description"], "ai_declaration.description",
        nonempty=declaration["used"],
    )
    return Submission(
        submission_id, student_id, assignment_id, timestamp, text, code,
        AIDeclaration(declaration["used"], description),
    )


# единая точка входа
def parse_submission(raw_json: str) -> Submission:
    return validate_submission(parse_json(raw_json))


# разбор файла заданий
def parse_assignments(raw_json: str) -> tuple[Assignment, ...]:
    values = parse_json(raw_json)
    if not isinstance(values, list):
        raise SchemaError("Ожидается список заданий.", "assignments")
    assignments = []
    seen_ids: set[str] = set()
    for index, value in enumerate(values):
        prefix = f"assignments[{index}]"
        data = _object(value, {
            "assignment_id", "title", "requirements", "template_text", "template_code",
        }, prefix)
        assignment_id = _string(data["assignment_id"], f"{prefix}.assignment_id", nonempty=True)
        if assignment_id in seen_ids:
            raise SchemaError("Идентификатор задания повторяется.", f"{prefix}.assignment_id")
        requirements = data["requirements"]
        if not isinstance(requirements, list):
            raise SchemaError("Ожидается список строк.", f"{prefix}.requirements")
        assignments.append(Assignment(
            assignment_id,
            _string(data["title"], f"{prefix}.title", nonempty=True),
            tuple(_string(item, f"{prefix}.requirements[{i}]", nonempty=True)
                  for i, item in enumerate(requirements)),
            _string(data["template_text"], f"{prefix}.template_text"),
            _string(data["template_code"], f"{prefix}.template_code"),
        ))
        seen_ids.add(assignment_id)
    return tuple(assignments)
