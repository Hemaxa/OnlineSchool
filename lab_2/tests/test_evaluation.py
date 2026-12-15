# проверка разделения семейств, метрик и выбора порога на наборе настройки

from copy import deepcopy
from pathlib import Path
import unittest
from online_school.evaluation import classification_metrics, evaluate, read_records, select_threshold, validate_dataset
from online_school.errors import SchemaError
from online_school.parsing import parse_assignments
from online_school.pipeline import iter_features
from online_school.similarity_models import configuration_hash, IndexedSubmission
from online_school.sources import JsonlSource

ROOT = Path(__file__).resolve().parents[1]


def corpus() -> tuple[list[IndexedSubmission], list[dict], list[dict], str]:
    assignments = parse_assignments((ROOT / 'data/similarity_assignments.json').read_text())
    errors = []
    with JsonlSource(ROOT / 'data/corpus.jsonl') as source:
        index = list(iter_features(source, assignments, errors))
    if errors:
        raise AssertionError(errors)
    return index, read_records(ROOT / 'data/manifest.jsonl'), read_records(ROOT / 'data/pairs.jsonl'), configuration_hash(assignments)


class EvaluationTests(unittest.TestCase):
    def test_corpus_size_provenance_and_no_family_leak(self) -> None:
        index, manifest, pairs, config = corpus()
        report = validate_dataset(index, manifest, pairs)
        self.assertGreaterEqual(report['submissions'], 30)
        self.assertGreaterEqual(report['pairs'], 40)
        self.assertGreaterEqual(report['template_only_pairs'], 5)
        self.assertFalse(set(report['families']['tune']) & set(report['families']['evaluation']))
        versions = [item for item in index if item.submission.student_id == 'student-0-0']
        self.assertEqual(len(versions), 2)
        self.assertTrue(all(row.get('origin') and row.get('transformation') for row in manifest))

    def test_family_leak_and_cross_split_pair_are_rejected(self) -> None:
        index, manifest, pairs, config = corpus()
        changed = deepcopy(manifest)
        changed[1]['split'] = 'evaluation'
        with self.assertRaises(SchemaError):
            validate_dataset(index, changed, pairs)
        changed_pairs = deepcopy(pairs)
        changed_pairs[0]['split'] = 'evaluation' if changed_pairs[0]['split'] == 'tune' else 'tune'
        with self.assertRaises(SchemaError):
            validate_dataset(index, manifest, changed_pairs)

    def test_metrics_and_abstention_denominators(self) -> None:
        rows = [dict(derivation_relation=truth, score=score)
                for truth, score in [(True, 1), (False, 1), (True, 0), (False, 0), (True, None)]]
        metrics = classification_metrics(rows, 0.5)
        self.assertEqual(metrics['confusion_matrix_decided'], {'tp': 1, 'fp': 1, 'tn': 1, 'fn': 1})
        self.assertEqual(metrics['precision_decided'], 0.5)
        self.assertEqual(metrics['recall_decided'], 0.5)
        self.assertEqual(metrics['f1_decided'], 0.5)
        self.assertEqual(metrics['undetermined_fraction'], 0.2)
        self.assertEqual(metrics['recall_all_positives'], 1 / 3)

    def test_threshold_rejects_evaluation_rows(self) -> None:
        with self.assertRaises(SchemaError):
            select_threshold([{'split': 'evaluation', 'score': 1, 'derivation_relation': True}])

    def test_same_fixed_pairs_and_reproducibility(self) -> None:
        index, manifest, pairs, config = corpus()
        result = evaluate(index, manifest, pairs, config)
        self.assertEqual(result, evaluate(index, manifest, pairs, config))
        self.assertEqual([(row['left_id'], row['right_id']) for row in result['methods']['token']['pairs']],
                         [(row['left_id'], row['right_id']) for row in result['methods']['ast']['pairs']])
        for method in ('token', 'ast'):
            tune = [row for row in result['methods'][method]['pairs'] if row['split'] == 'tune']
            self.assertEqual(result['methods'][method]['threshold'], select_threshold(tune))


if __name__ == '__main__':
    unittest.main()
