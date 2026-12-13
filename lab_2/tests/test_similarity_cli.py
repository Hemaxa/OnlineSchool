# проверки jsonl-интерфейса, ошибок аргументов и версий шаблона

from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from online_school.similarity_cli import main

ROOT = Path(__file__).resolve().parents[1]


def run_cli(arguments: list[str]) -> tuple[int, list[dict]]:
    output = StringIO()
    with redirect_stdout(output):
        status = main(arguments)
    return status, [json.loads(line) for line in output.getvalue().splitlines()]


class SimilarityCliTests(unittest.TestCase):
    def test_top_and_jsonl_summary(self) -> None:
        status, rows = run_cli(['top', str(ROOT / 'data/corpus.jsonl'), '--assignments',
                               str(ROOT / 'data/similarity_assignments.json'), '--submission-id',
                               'f0-v0', '--top-k', '3', '--method', 'ast', '--threshold', '0.5'])
        self.assertEqual(status, 0)
        self.assertEqual(rows[-1]['type'], 'summary')
        self.assertEqual(rows[-1]['indexed'], 45)
        self.assertEqual(len(rows[:-1]), 3)
        self.assertTrue(all(row['right_id'] not in ('f0-v0', 'f0-v4', 'foreign-0') for row in rows[:-1]))
        self.assertTrue(all(row['threshold'] == 0.5 for row in rows[:-1]))

    def test_bad_arguments_are_rejected_even_without_submissions(self) -> None:
        for extra in (['--method', 'unknown'], ['--threshold', 'nan'], ['--threshold', '2']):
            with self.subTest(extra=extra), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as caught:
                main(['compare', 'missing.jsonl', *extra])
            self.assertEqual(caught.exception.code, 2)

    def test_errors_continue_and_empty_file_has_summary(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'data.jsonl'
            path.write_text('{broken\n' + (ROOT / 'data/corpus.jsonl').read_text().splitlines()[0] + '\n')
            status, rows = run_cli(['compare', str(path), '--assignments', str(ROOT / 'data/similarity_assignments.json')])
            self.assertEqual(status, 1)
            self.assertEqual(rows[-1]['indexed'], 1)
            self.assertEqual(rows[-1]['errors'][0]['line'], 1)
            path.write_text('')
            status, rows = run_cli(['compare', str(path), '--assignments', str(ROOT / 'data/similarity_assignments.json')])
            self.assertEqual(status, 0)
            self.assertEqual(rows[-1]['indexed'], 0)

    def test_missing_file_is_structured_error(self) -> None:
        status, rows = run_cli(['compare', str(ROOT / 'missing'), '--assignments', str(ROOT / 'data/similarity_assignments.json')])
        self.assertEqual(status, 1)
        self.assertEqual(rows[0]['code'], 'file_error')

    def test_template_changes_report_identity(self) -> None:
        reports = []
        for name in ('similarity_assignments.json', 'assignments_new_template.json'):
            status, rows = run_cli(['top', str(ROOT / 'data/corpus.jsonl'), '--assignments',
                                   str(ROOT / 'data' / name), '--submission-id', 'f1-v0', '--top-k', '1'])
            self.assertEqual(status, 0)
            reports.append(rows[0])
        self.assertNotEqual(reports[0]['report_id'], reports[1]['report_id'])


if __name__ == '__main__':
    unittest.main()
