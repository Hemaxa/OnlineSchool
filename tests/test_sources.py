from contextlib import nullcontext
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from online_school.intake import import_submissions
from online_school.sources import InMemorySource, JsonlSource
from tests.helpers import intake, submission_data


class SourceContractTests(unittest.TestCase):
    def test_same_contract_for_both_sources(self) -> None:
        data = submission_data()
        lines = [
            json.dumps(data) + "\n", "{broken\n", json.dumps(data) + "\n",
            json.dumps({**data, "submission_id": "sub-002"}) + "\n",
        ]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "submissions.jsonl"
            path.write_text("".join(lines), encoding="utf-8")
            for name in ("memory", "jsonl"):
                manager = nullcontext(InMemorySource(lines)) if name == "memory" else JsonlSource(path)
                with self.subTest(source=name), manager as source:
                    service, repository = intake()
                    report = import_submissions(source, service)
                    self.assertEqual((report.accepted, report.duplicate), (2, 1))
                    self.assertEqual(report.errors[0]["line"], 2)
                    self.assertEqual(report.errors[0]["code"], "invalid_json")
                    self.assertEqual(len(repository), 2)
            self.assertEqual(len(lines), 4)

    def test_empty_sources(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "empty.jsonl"
            path.write_text("", encoding="utf-8")
            for source in (InMemorySource([]), JsonlSource(path)):
                manager = source if isinstance(source, JsonlSource) else nullcontext(source)
                with self.subTest(source=type(source).__name__), manager as opened:
                    service, repository = intake()
                    self.assertEqual(import_submissions(opened, service).to_dict(), {
                        "accepted": 0, "duplicate": 0, "errors": [],
                    })
                    self.assertEqual(len(repository), 0)


class ResourceTests(unittest.TestCase):
    def test_file_closes_after_normal_exit_error_and_break(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "file.jsonl"
            path.write_text("first\nsecond\n", encoding="utf-8")
            for mode in ("normal", "error", "break"):
                source = JsonlSource(path)
                with self.subTest(mode=mode):
                    try:
                        with source:
                            self.assertFalse(source.closed)
                            iterator = iter(source)
                            if mode == "error":
                                raise RuntimeError("Ошибка потребителя")
                            for line in iterator:
                                if mode == "break":
                                    break
                    except RuntimeError as error:
                        self.assertEqual(str(error), "Ошибка потребителя")
                    self.assertTrue(source.closed)
                    # Проверяем настоящий файловый итератор, а не только наш флаг.
                    with self.assertRaises(ValueError):
                        next(iterator)

    def test_source_requires_with(self) -> None:
        source = JsonlSource("missing.jsonl")
        with self.assertRaises(RuntimeError):
            iter(source)


if __name__ == "__main__":
    unittest.main()
