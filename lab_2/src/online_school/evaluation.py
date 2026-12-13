# выбор порога только на настройке и независимая оценка на других семействах

from collections import Counter
from pathlib import Path
import json
from online_school.comparison import METHODS, compare_pair
from online_school.errors import SchemaError
from online_school.parsing import parse_json
from online_school.similarity_models import IndexedSubmission


def read_records(path: Path) -> list[dict[str, object]]:
    rows = []
    with path.open(encoding='utf-8') as stream:
        for number, line in enumerate(stream, 1):
            value = parse_json(line)
            if not isinstance(value, dict):
                raise SchemaError(f'Ожидается объект в строке {number}.', str(path))
            rows.append(value)
    return rows


def validate_dataset(index: list[IndexedSubmission], manifest: list[dict], pairs: list[dict]) -> dict:
    submissions = {item.submission.submission_id: item.submission for item in index}
    metadata = {row['submission_id']: row for row in manifest}
    if len(metadata) != len(manifest) or set(metadata) != set(submissions):
        raise SchemaError('Manifest должен однозначно описывать все сдачи.', 'manifest')
    families = {'tune': set(), 'evaluation': set()}
    for identifier, row in metadata.items():
        split = row['split']
        if split not in families or not isinstance(row['family_id'], str) or not row['family_id']:
            raise SchemaError('Неверные split или family_id.', 'manifest')
        if row['assignment_id'] != submissions[identifier].assignment_id or not row.get('origin'):
            raise SchemaError('Не совпало задание или отсутствует происхождение.', identifier)
        families[split].add(row['family_id'])
        parent = row.get('parent_id')
        if parent is not None and (parent not in metadata or metadata[parent]['family_id'] != row['family_id']):
            raise SchemaError('Производный вариант должен оставаться в семействе родителя.', identifier)
    if families['tune'] & families['evaluation']:
        raise SchemaError('Утечка семейств между настройкой и оценкой.', 'family_id')
    seen = set()
    for pair in pairs:
        left, right = pair['left_id'], pair['right_id']
        if left not in submissions or right not in submissions or left == right:
            raise SchemaError('Неизвестная сдача или self-match в разметке.', 'pairs')
        a, b = submissions[left], submissions[right]
        if a.assignment_id != b.assignment_id or a.student_id == b.student_id:
            raise SchemaError('Пара должна содержать разных студентов одного задания.', 'pairs')
        if metadata[left]['split'] != pair['split'] or metadata[right]['split'] != pair['split']:
            raise SchemaError('Пара пересекает границу настройки и оценки.', 'split')
        if type(pair['derivation_relation']) is not bool or type(pair['template_only']) is not bool:
            raise SchemaError('Разметка должна содержать boolean.', 'pairs')
        related = metadata[left]['family_id'] == metadata[right]['family_id']
        if pair['derivation_relation'] != related or (related and pair['template_only']):
            raise SchemaError('Разметка противоречит происхождению.', 'derivation_relation')
        key = tuple(sorted((left, right)))
        if key in seen:
            raise SchemaError('Повторная размеченная пара.', 'pairs')
        seen.add(key)
    return {'submissions': len(index), 'pairs': len(pairs),
            'families': {key: sorted(value) for key, value in families.items()},
            'template_only_pairs': sum(pair['template_only'] for pair in pairs),
            'split_pairs': dict(Counter(pair['split'] for pair in pairs))}


def classification_metrics(rows: list[dict], threshold: float) -> dict:
    matrix = {'tp': 0, 'fp': 0, 'tn': 0, 'fn': 0}
    unknown = {'positive': 0, 'negative': 0}
    for row in rows:
        expected = row['derivation_relation']
        if row['score'] is None:
            unknown['positive' if expected else 'negative'] += 1
            continue
        predicted = row['score'] >= threshold
        key = ('tp' if expected else 'fp') if predicted else ('fn' if expected else 'tn')
        matrix[key] += 1
    precision = matrix['tp'] / (matrix['tp'] + matrix['fp']) if matrix['tp'] + matrix['fp'] else 0.0
    recall = matrix['tp'] / (matrix['tp'] + matrix['fn']) if matrix['tp'] + matrix['fn'] else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    total_unknown = sum(unknown.values())
    positives = matrix['tp'] + matrix['fn'] + unknown['positive']
    return {'confusion_matrix_decided': matrix, 'precision_decided': precision,
            'recall_decided': recall, 'f1_decided': f1, 'undetermined': unknown,
            'undetermined_fraction': total_unknown / len(rows) if rows else 0.0,
            'recall_all_positives': matrix['tp'] / positives if positives else 0.0,
            'total': len(rows)}


def select_threshold(rows: list[dict]) -> float:
    if not rows or any(row['split'] != 'tune' for row in rows):
        raise SchemaError('Порог выбирается только по tune.', 'split')
    # при одинаковом f1 выбираем более строгий порог, сетка фиксируется заранее
    candidates = [i / 100 for i in range(1, 101)]
    return max(candidates, key=lambda threshold: (classification_metrics(rows, threshold)['f1_decided'], threshold))


def evaluate(index: list[IndexedSubmission], manifest: list[dict], pairs: list[dict], config_hash: str) -> dict:
    dataset = validate_dataset(index, manifest, pairs)
    by_id = {item.submission.submission_id: item for item in index}
    methods = {}
    for method in METHODS:
        rows = []
        for pair in pairs:
            report = compare_pair(by_id[pair['left_id']], by_id[pair['right_id']], method, config_hash)
            rows.append({**pair, 'score': report.score, 'status': report.status})
        tune = [row for row in rows if row['split'] == 'tune']
        assessment = [row for row in rows if row['split'] == 'evaluation']
        threshold = select_threshold(tune)
        for row in rows:
            row['review_required'] = None if row['score'] is None else row['score'] >= threshold
        methods[method] = {
            'threshold': threshold, 'tune': classification_metrics(tune, threshold),
            'evaluation': classification_metrics(assessment, threshold), 'pairs': rows,
            'mistakes_or_abstentions': [row for row in assessment if row['score'] is None
                                       or row['review_required'] != row['derivation_relation']],
        }
    return {'report_version': '2.0.0', 'config_hash': config_hash, 'seed': 20261213,
            'threshold_grid': '0.01..1.00 step 0.01; max tune f1, then max threshold',
            'dataset': dataset, 'methods': methods,
            'warning': 'Учебное происхождение примеров, не вердикт о плагиате и не оценка на реальных студентах.'}
