# кэш проверяется по полным отчётам, включая исходные цитаты и диагностику

from dataclasses import replace
from pathlib import Path
import unittest
from online_school.comparison import compare_pair, eligible_pairs
from online_school.features import FeatureBuilder
from online_school.pipeline import iter_features
from online_school.parsing import parse_assignments
from online_school.sources import JsonlSource
from tests.test_evaluation import corpus

ROOT = Path(__file__).resolve().parents[1]


class CacheTests(unittest.TestCase):
    def test_all_pair_reports_unchanged(self) -> None:
        assignments = parse_assignments((ROOT / 'data/similarity_assignments.json').read_text())
        variants = []
        for size in (0, 128):
            with JsonlSource(ROOT / 'data/corpus.jsonl') as source:
                errors = []
                index = list(iter_features(source, assignments, errors, FeatureBuilder(size)))
            self.assertEqual(errors, [])
            variants.append([compare_pair(a, b, method, 'same').to_dict()
                             for a, b in eligible_pairs(index) for method in ('token', 'ast')])
        self.assertEqual(*variants)

    def test_template_invalidation_and_bounded_cache(self) -> None:
        index, manifest, pairs, config = corpus()
        submission = index[0].submission
        builder = FeatureBuilder(1)
        original = builder.build(submission, '')
        repeated = builder.build(replace(submission, submission_id='other'), '')
        self.assertIs(original.ast, repeated.ast)
        self.assertNotEqual(original.submission.submission_id, repeated.submission.submission_id)
        changed = builder.build(submission, submission.code)
        self.assertFalse(changed.token.values)
        self.assertEqual(builder.hits, 1)
        self.assertEqual(builder.misses, 2)
        self.assertEqual(len(builder._cache), 1)
        with self.assertRaises(TypeError):
            original.token.values['changed'] = None


if __name__ == '__main__':
    unittest.main()
