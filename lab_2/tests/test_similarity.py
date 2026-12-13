# контрактные проверки двух методов и ленивой обработки

from collections.abc import Iterator
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from online_school.comparison import compare_pair, eligible_pairs, top_candidates
from online_school.errors import AnalysisError
from online_school.features import FeatureBuilder
from online_school.pipeline import iter_features
from online_school.similarity_models import configuration_hash, IndexedSubmission
from tests.helpers import assignment, submission_data
from online_school.parsing import validate_submission


def indexed(code: str, identifier: str = 'a', student: str = 's1', template: str = '') -> IndexedSubmission:
    data = {**submission_data(), 'submission_id': identifier, 'student_id': student, 'code': code}
    return FeatureBuilder().build(validate_submission(data), template)


class SimilarityTests(unittest.TestCase):
    def test_exact_copy_formatting_and_comments(self) -> None:
        for method in ('token', 'ast'):
            a = indexed('total = 1 + 2\nprint(total)\n')
            b = indexed('# комментарий\ntotal=1+2\n\nprint(total)\n', 'b', 's2')
            self.assertEqual(compare_pair(a, b, method, 'config').score, 1.0)

    def test_renaming_and_independent_solution(self) -> None:
        a = indexed('total = sum(values)\nprint(total)')
        b = indexed('answer = sum(numbers)\nprint(answer)', 'b', 's2')
        c = indexed('for x in range(20):\n    if x > 10:\n        break', 'c', 's3')
        self.assertEqual(compare_pair(a, b, 'ast', 'config').score, 1.0)
        self.assertLess(compare_pair(a, b, 'token', 'config').score, 1.0)
        self.assertLess(compare_pair(a, c, 'ast', 'config').score, 1.0)

    def test_template_empty_and_syntax_error(self) -> None:
        for method in ('token', 'ast'):
            a = indexed('values = [1, 2, 3]\n', template='values = [1, 2, 3]')
            b = indexed('values = [1, 2, 3]\n', 'b', 's2', 'values = [1, 2, 3]')
            report = compare_pair(a, b, method, 'config', 0.5)
            self.assertIsNone(report.score)
            self.assertIsNone(report.review_required)
            self.assertEqual(len(report.template_left), 1)
            self.assertEqual(report.status, 'insufficient_data')
            empty = indexed('', 'empty', 's3')
            self.assertIsNone(compare_pair(empty, indexed('', 'e2', 's4'), method, 'config').score)
        invalid = indexed('def broken(:\n', 'bad', 's5')
        report = compare_pair(invalid, indexed('print(1)', 'ok', 's6'), 'ast', 'config')
        self.assertIsNone(report.score)
        self.assertIn('SyntaxError', report.diagnostics[0])

    def test_self_same_student_and_foreign_assignment(self) -> None:
        a = indexed('print(1)')
        version = indexed('print(2)', 'version', 's1')
        other = indexed('print(1)', 'other', 's2')
        foreign = replace(other, submission=replace(other.submission, assignment_id='other'))
        for b in (a, version, foreign):
            with self.assertRaises(AnalysisError):
                compare_pair(a, b, 'token', 'config')
        candidates = top_candidates([a, version, other, foreign], 'a', 'token', 'config')
        self.assertEqual([item.right_id for item in candidates], ['other'])
        self.assertEqual(len(list(eligible_pairs([a, version, other, foreign]))), 2)

    def test_common_contract_and_original_evidence(self) -> None:
        a = indexed('# шаблон\n\nanswer = 2\nprint(answer)', template='# шаблон')
        b = indexed('\n\nother = 2\nprint(other)', 'b', 's2')
        for method in ('token', 'ast'):
            report = compare_pair(a, b, method, 'config', 0.5)
            reverse = compare_pair(b, a, method, 'config', 0.5)
            self.assertEqual(report.score, reverse.score)
            self.assertGreaterEqual(report.score, 0)
            self.assertLessEqual(report.score, 1)
            for evidence in report.evidence:
                for item, span in ((a, evidence.left), (b, evidence.right)):
                    lines = item.submission.code.splitlines()
                    self.assertGreaterEqual(span.start_line, 1)
                    self.assertLessEqual(span.end_line, len(lines))
                    self.assertEqual(span.quote, '\n'.join(lines[span.start_line - 1:span.end_line]))
            json.dumps(report.to_dict())
        self.assertEqual(a.submission.code, '# шаблон\n\nanswer = 2\nprint(answer)')

    def test_pipeline_is_lazy_and_continues_after_error(self) -> None:
        consumed = []
        def lines() -> Iterator[str]:
            for line in (json.dumps(submission_data()), '{broken', json.dumps({**submission_data(), 'submission_id': 'b'})):
                consumed.append(line)
                yield line
        errors = []
        pipeline = iter_features(lines(), (assignment(),), errors)
        self.assertEqual(consumed, [])
        next(pipeline)
        self.assertEqual(len(consumed), 1)
        self.assertEqual(len(list(pipeline)), 1)
        self.assertEqual(errors[0]['line'], 2)

    def test_feature_extraction_never_executes_received_code(self) -> None:
        with TemporaryDirectory() as directory:
            marker = Path(directory) / 'must-not-exist'
            code = f'from pathlib import Path\nPath({str(marker)!r}).touch()'
            result = indexed(code)
            self.assertTrue(result.token.values)
            self.assertTrue(result.ast.values)
            self.assertFalse(marker.exists())

    def test_configuration_changes_with_template(self) -> None:
        self.assertNotEqual(configuration_hash((assignment(),)), configuration_hash((replace(assignment(), template_code='new'),)))


if __name__ == '__main__':
    unittest.main()
