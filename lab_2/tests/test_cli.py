from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from online_school.cli import main
from online_school.config import create_analyzer_registry
from online_school.contracts import AnalysisContext
from online_school.models import AnalysisReport, Submission


ROOT = Path(__file__).resolve().parents[1]


def run_cli(command: str, filename: str, *extra: str) -> tuple[int, dict[str, object]]:
    output = StringIO()
    with redirect_stdout(output):
        status = main([
            command, str(ROOT / "data" / filename),
            "--assignments", str(ROOT / "data/assignments.json"), *extra,
        ])
    return status, json.loads(output.getvalue())


class CliTests(unittest.TestCase):
    def test_successful_import(self) -> None:
        status, report = run_cli("import", "submissions.jsonl")
        self.assertEqual(status, 0)
        self.assertEqual(report, {"accepted": 3, "duplicate": 1, "errors": []})

    def test_invalid_lines_include_line_numbers(self) -> None:
        status, report = run_cli("import", "invalid_submissions.jsonl")
        self.assertEqual(status, 1)
        self.assertEqual(report["accepted"], 1)
        self.assertEqual(len(report["errors"]), 6)
        self.assertEqual([item["line"] for item in report["errors"]], list(range(1, 7)))

    def test_conflict_import(self) -> None:
        status, report = run_cli("import", "conflict_submissions.jsonl")
        self.assertEqual(status, 1)
        self.assertEqual((report["accepted"], report["duplicate"]), (2, 1))
        self.assertEqual(report["errors"][0]["code"], "conflict")
        self.assertEqual(report["errors"][0]["line"], 2)

    def test_analysis_and_selection(self) -> None:
        for extra, count in (((), 6), (("--analyzer", "length"), 3)):
            with self.subTest(extra=extra):
                status, report = run_cli("analyze", "submissions.jsonl", *extra)
                self.assertEqual(status, 0)
                self.assertEqual(len(report["reports"]), count)
                self.assertEqual(report["errors"], [])

    def test_analyzer_error_does_not_stop_other_analyzers(self) -> None:
        class BrokenAnalyzer:
            def analyze(self, submission: Submission, context: AnalysisContext) -> AnalysisReport:
                raise RuntimeError("Тестовый сбой")

        registry = create_analyzer_registry()
        registry["broken"] = BrokenAnalyzer
        with patch("online_school.cli.create_analyzer_registry", return_value=registry):
            status, report = run_cli("analyze", "submissions.jsonl")
        self.assertEqual(status, 1)
        self.assertEqual(len(report["reports"]), 6)
        self.assertEqual(len(report["errors"]), 3)
        self.assertTrue(all(item["code"] == "analyzer_error" for item in report["errors"]))

    def test_missing_file_is_json_error(self) -> None:
        status, report = run_cli("import", "missing.jsonl")
        self.assertEqual(status, 1)
        self.assertEqual(report["errors"][0]["code"], "file_error")


if __name__ == "__main__":
    unittest.main()
