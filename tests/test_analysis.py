from copy import deepcopy
from dataclasses import asdict, replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from examples.third_analyzer import AIDeclarationAnalyzer
from online_school.analysis import AnalysisService
from online_school.analyzers import LengthAnalyzer, TemplateAnalyzer
from online_school.config import create_analyzer_registry
from online_school.contracts import AnalysisContext
from online_school.errors import AnalysisError
from online_school.models import AIDeclaration, AnalysisReport, Submission
from online_school.parsing import validate_submission
from online_school.repositories import InMemoryAssignmentRepository, InMemorySubmissionRepository
from tests.helpers import assignment, submission_data


def context() -> AnalysisContext:
    return AnalysisContext(assignment(), InMemorySubmissionRepository())


class AnalyzerContractTests(unittest.TestCase):
    def test_common_contract_for_both_analyzers(self) -> None:
        submission = validate_submission(submission_data())
        snapshot = deepcopy(asdict(submission))
        for analyzer in (LengthAnalyzer(), TemplateAnalyzer()):
            with self.subTest(analyzer=type(analyzer).__name__):
                report = analyzer.analyze(submission, context())
                self.assertIsInstance(report, AnalysisReport)
                self.assertEqual(report.submission_id, submission.submission_id)
                self.assertTrue(report.analyzer_id)
                self.assertTrue(report.analyzer_version)
                self.assertTrue(report.rubric_feedback)
                self.assertTrue(all(item.score is None for item in report.rubric_feedback))
                if report.similarity is not None:
                    self.assertGreaterEqual(report.similarity, 0.0)
                    self.assertLessEqual(report.similarity, 1.0)
                for evidence in report.evidence:
                    self.assertIn(evidence.source, ("text", "code"))
                    lines = getattr(submission, evidence.source).splitlines()
                    self.assertGreaterEqual(evidence.start_line, 1)
                    self.assertLessEqual(evidence.start_line, evidence.end_line)
                    self.assertLessEqual(evidence.end_line, len(lines))
                    self.assertEqual(evidence.quote, "\n".join(lines[evidence.start_line - 1:evidence.end_line]))
                self.assertEqual(asdict(submission), snapshot)
                self.assertEqual(report, analyzer.analyze(submission, context()))
                json.dumps(report.to_dict())  # Отчёт пригоден для JSON-вывода.

    def test_length_counts_only_nonempty_lines(self) -> None:
        submission = replace(validate_submission(submission_data()), text="\n  \nответ\r\n", code="a\n\nb\n")
        report = LengthAnalyzer().analyze(submission, context())
        self.assertEqual(report.rubric_feedback[0].message, "Непустых строк текста: 1.")
        self.assertEqual(report.rubric_feedback[1].message, "Непустых строк кода: 2.")
        self.assertIsNone(report.similarity)

    def test_template_uses_exact_lines_and_original_numbers(self) -> None:
        submission = replace(
            validate_submission(submission_data()),
            text="Введение\n\nРазрешено\n Разрешено\n",
            code="\r\nprint(1)\r\nprint(1)\r\n print(1)\r\n",
        )
        custom_assignment = replace(assignment(), template_text="Разрешено", template_code="print(1)")
        custom_context = AnalysisContext(custom_assignment, InMemorySubmissionRepository())
        report = TemplateAnalyzer().analyze(submission, custom_context)
        self.assertEqual([(item.source, item.start_line) for item in report.evidence], [
            ("text", 3), ("code", 2), ("code", 3),
        ])
        self.assertEqual(report.similarity, 3 / 6)
        self.assertIn("разрешено", report.rubric_feedback[0].message)

    def test_empty_submission_does_not_divide_by_zero(self) -> None:
        submission = replace(validate_submission(submission_data()), text="\n ", code="")
        report = TemplateAnalyzer().analyze(submission, context())
        self.assertEqual(report.similarity, 0.0)
        self.assertEqual(report.evidence, ())

    def test_code_is_never_executed(self) -> None:
        with TemporaryDirectory() as directory:
            marker = Path(directory) / "must-not-exist"
            code = f"from pathlib import Path\nPath({str(marker)!r}).touch()"
            submission = replace(validate_submission(submission_data()), code=code)
            for analyzer in (LengthAnalyzer(), TemplateAnalyzer()):
                analyzer.analyze(submission, context())
            self.assertFalse(marker.exists())


class AnalysisServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.submission = validate_submission(submission_data())
        self.submissions = InMemorySubmissionRepository()
        self.submissions.add(self.submission)
        self.assignments = InMemoryAssignmentRepository([assignment()])

    def test_third_analyzer_connects_through_registry(self) -> None:
        registry = create_analyzer_registry()
        registry["ai_declaration"] = AIDeclarationAnalyzer
        service = AnalysisService(self.submissions, self.assignments, registry)
        for analyzer_id in registry:
            with self.subTest(analyzer_id=analyzer_id):
                self.assertEqual(service.analyze(self.submission, analyzer_id).analyzer_id, analyzer_id)

    def test_analyzer_error_keeps_original_data(self) -> None:
        class BrokenAnalyzer:
            def analyze(self, submission: Submission, context: AnalysisContext) -> AnalysisReport:
                raise RuntimeError("Тестовый сбой")

        service = AnalysisService(self.submissions, self.assignments, {"broken": BrokenAnalyzer})
        with self.assertRaises(AnalysisError) as caught:
            service.analyze(self.submission, "broken")
        self.assertEqual(caught.exception.code, "analyzer_error")
        self.assertIn("Тестовый сбой", caught.exception.message)
        self.assertIs(self.submissions.get(self.submission.submission_id), self.submission)

    def test_unknown_analyzer(self) -> None:
        service = AnalysisService(self.submissions, self.assignments, create_analyzer_registry())
        with self.assertRaises(AnalysisError):
            service.analyze(self.submission, "unknown")

    def test_ai_demo_checks_description_when_used(self) -> None:
        analyzer = AIDeclarationAnalyzer()
        for used, description, expected in (
            (False, "", "не использовался"),
            (True, "Помощь с пояснением", "заполнено"),
            (True, " ", "отсутствует"),
        ):
            # Прямой dataclass-конструктор не валидирует типы и бизнес-правила.
            # В обычном приёме последний случай отсекается раньше, парсером.
            submission = replace(self.submission, ai_declaration=AIDeclaration(used, description))
            with self.subTest(used=used, description=description):
                report = analyzer.analyze(submission, context())
                self.assertIn(expected, report.rubric_feedback[0].message)


if __name__ == "__main__":
    unittest.main()
