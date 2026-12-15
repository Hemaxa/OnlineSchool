from copy import deepcopy
from dataclasses import FrozenInstanceError
import json
import unittest

from online_school.errors import ConflictError, FormatError, SchemaError
from online_school.intake import import_submissions
from online_school.parsing import parse_assignments, parse_submission, validate_submission
from tests.helpers import intake, submission_data


class ParsingTests(unittest.TestCase):
    def test_valid_submission_and_input_unchanged(self) -> None:
        original = submission_data()
        snapshot = deepcopy(original)
        submission = validate_submission(original)
        self.assertEqual(original, snapshot)
        self.assertEqual(submission.code, original["code"])
        self.assertIsNotNone(submission.timestamp.utcoffset())
        with self.assertRaises(FrozenInstanceError):
            submission.text = "изменено"
        with self.assertRaises(FrozenInstanceError):
            submission.ai_declaration.used = True

    def test_invalid_json(self) -> None:
        for value in ('{"broken":', '{"number": NaN}'):
            with self.subTest(value=value), self.assertRaises(FormatError):
                parse_submission(value)

    def test_schema_errors_have_fields(self) -> None:
        cases = [
            ("timestamp", "вчера"),
            ("timestamp", "0001-01-01T00:00:00+03:00"),
            ("timestamp", "9999-12-31T23:59:59-03:00"),
            ("text", "\ud800"),
            ("code", "\udfff"),
            ("timestamp", "2026-02-30T18:00:00+03:00"),
            ("timestamp", "2026-10-25T18:00:00"),
            ("student_id", "  "),
            ("student_id", 123),
            ("code", ["print(1)"]),
            ("text", None),
            ("extra", "лишнее поле"),
            ("ai_declaration", "не объект"),
        ]
        for field, value in cases:
            data = submission_data()
            data[field] = value
            snapshot = deepcopy(data)
            with self.subTest(field=field, value=value):
                with self.assertRaises(SchemaError) as caught:
                    validate_submission(data)
                self.assertEqual(caught.exception.field, field)
                self.assertEqual(caught.exception.code, "schema_error")
                self.assertTrue(caught.exception.message)
                self.assertEqual(data, snapshot)

    def test_missing_field_and_non_object(self) -> None:
        data = submission_data()
        del data["student_id"]
        with self.assertRaises(SchemaError) as caught:
            validate_submission(data)
        self.assertEqual(caught.exception.field, "student_id")
        for value in ([], None, "text", 42):
            with self.subTest(value=value), self.assertRaises(SchemaError):
                validate_submission(value)

    def test_ai_declaration(self) -> None:
        cases = [
            ({"used": "false", "description": ""}, "ai_declaration.used"),
            ({"used": 1, "description": "помощь"}, "ai_declaration.used"),
            ({"used": True, "description": "  "}, "ai_declaration.description"),
            ({"used": False}, "ai_declaration.description"),
            ({"used": False, "description": "", "other": 1}, "ai_declaration.other"),
        ]
        for declaration, field in cases:
            data = submission_data()
            data["ai_declaration"] = declaration
            with self.subTest(declaration=declaration), self.assertRaises(SchemaError) as caught:
                validate_submission(data)
            self.assertEqual(caught.exception.field, field)
        data = submission_data()
        data["ai_declaration"] = {"used": True, "description": "ИИ помог объяснить ошибку."}
        self.assertTrue(validate_submission(data).ai_declaration.used)

    def test_hash_ignores_json_format_and_equivalent_timezone(self) -> None:
        data = submission_data()
        first = parse_submission(json.dumps(data))
        data["timestamp"] = "2026-10-25T15:00:00Z"
        second = parse_submission(json.dumps(data, sort_keys=True, indent=2))
        self.assertEqual(first.content_hash, second.content_hash)

    def test_assignments_validation(self) -> None:
        data = [{
            "assignment_id": "python-1", "title": "Сумма", "requirements": ["Вывести сумму"],
            "template_text": "", "template_code": "",
        }]
        self.assertEqual(parse_assignments(json.dumps(data))[0].assignment_id, "python-1")
        with self.assertRaises(SchemaError):
            parse_assignments(json.dumps(data * 2))
        data[0]["requirements"] = "не список"
        with self.assertRaises(SchemaError):
            parse_assignments(json.dumps(data))


class IntakeTests(unittest.TestCase):
    def test_accept_duplicate_and_conflict(self) -> None:
        service, repository = intake()
        data = submission_data()
        original = service.accept(json.dumps(data))
        duplicate = service.accept(json.dumps(data, sort_keys=True))
        self.assertFalse(original.duplicate)
        self.assertTrue(duplicate.duplicate)
        self.assertIs(duplicate.submission, original.submission)
        self.assertEqual(len(repository), 1)
        data["code"] = "print(999)"
        with self.assertRaises(ConflictError) as caught:
            service.accept(json.dumps(data))
        self.assertEqual(caught.exception.code, "conflict")
        self.assertIs(repository.get("sub-001"), original.submission)

    def test_new_version_uses_new_id(self) -> None:
        service, repository = intake()
        data = submission_data()
        service.accept(json.dumps(data))
        data.update(submission_id="sub-002", code="print(6)")
        service.accept(json.dumps(data))
        self.assertEqual(len(repository), 2)

    def test_unknown_assignment(self) -> None:
        service, repository = intake()
        data = submission_data()
        data["assignment_id"] = "unknown"
        with self.assertRaises(SchemaError) as caught:
            service.accept(json.dumps(data))
        self.assertEqual(caught.exception.field, "assignment_id")
        self.assertEqual(len(repository), 0)

    def test_import_continues_after_broken_json(self) -> None:
        first = submission_data()
        second = {**first, "submission_id": "sub-002"}
        cases = {
            "syntax": "{broken",
            "number": "1" * 5000 + "x",
            "timestamp": json.dumps({**first, "timestamp": "0001-01-01T00:00:00+03:00"}),
            "unicode": json.dumps({**first, "text": "\ud800"}),
            "field": json.dumps({**first, "\udfff": True}),
        }
        for name, line in cases.items():
            with self.subTest(case=name):
                service, repository = intake()
                report = import_submissions([
                    json.dumps(first), line, json.dumps(first), json.dumps(second),
                    json.dumps({**first, "code": "другое содержимое"}),
                ], service)
                self.assertEqual((report.accepted, report.duplicate), (2, 1))
                self.assertEqual([error["line"] for error in report.errors], [2, 5])
                self.assertEqual(report.errors[1]["code"], "conflict")
                expected = "invalid_json" if name in ("syntax", "number") else "schema_error"
                self.assertEqual(report.errors[0]["code"], expected)
                json.dumps(report.to_dict(), ensure_ascii=False).encode("utf-8")
                self.assertEqual(len(repository), 2)


if __name__ == "__main__":
    unittest.main()
