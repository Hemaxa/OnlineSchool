# воспроизводимый учебный корпус без реальных студенческих работ

from itertools import combinations
import io
import json
from pathlib import Path
import random
import tokenize

SEED = 20261213
TEMPLATE = '# разрешённый шаблон\nvalues = [1, 2, 3]\n'
BODIES = [
    'total = 0\nfor value in values:\n    total += value\nprint(total)\n',
    'print(sum(values))\n',
    'total = sum(value for value in values)\nprint(total)\n',
    "print(__import__('functools').reduce(lambda acc, value: acc + value, values, 0))\n",
    'def solve(items):\n    if not items:\n        return 0\n    return items[0] + solve(items[1:])\nprint(solve(values))\n',
    'items = iter(values)\nresult = 0\nwhile (value := next(items, None)) is not None:\n    result += value\nprint(result)\n',
    'result = 0\nfor i in range(len(values)):\n    result = result + values[i]\nprint(result)\n',
    'def combine(a, b):\n    return a + b\nresult = 0\nfor item in values:\n    result = combine(result, item)\nprint(result)\n',
]


def renamed(code: str) -> str:
    names = {'total': 'answer', 'value': 'element', 'result': 'answer',
             'items': 'numbers', 'solve': 'calculate', 'i': 'position',
             'acc': 'running', 'combine': 'merge', 'item': 'element'}
    tokens = []
    for token in tokenize.generate_tokens(io.StringIO(code).readline):
        if token.type == tokenize.NAME and token.string in names:
            token = token._replace(string=names[token.string])
        tokens.append(token)
    return tokenize.untokenize(tokens)


def write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.write_text(''.join(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n' for row in rows))


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    data = root / 'data'
    submissions, manifest = [], []
    for family, body in enumerate(BODIES):
        split = 'tune' if family < 4 else 'evaluation'
        variants = [body, body, '\n' + body.replace(' = ', '=').replace('\n', '\n\n'), renamed(body), body + 'print("готово")\n']
        for variant, content in enumerate(variants):
            identifier = f'f{family}-v{variant}'
            submissions.append({
                'submission_id': identifier, 'student_id': f'student-{family}-{0 if variant == 4 else variant}',
                'assignment_id': 'sum', 'timestamp': f'2026-12-01T10:0{variant}:00+03:00',
                'text': 'Вымышленный учебный пример.', 'code': TEMPLATE + content,
                'ai_declaration': {'used': False, 'description': ''},
            })
            manifest.append({
                'submission_id': identifier, 'assignment_id': 'sum', 'family_id': f'family-{family}',
                'split': split, 'parent_id': None if variant == 0 else f'f{family}-v0',
                'transformation': ['original', 'exact_copy', 'formatting', 'renaming', 'new_version'][variant],
                'origin': f'synthetic:build_corpus.py:BODIES[{family}]',
            })
    # отдельные семейства имеют общий разрешённый шаблон, но не общее решение
    for number in range(4):
        identifier = f'template-{number}'
        submissions.append({**submissions[0], 'submission_id': identifier,
                            'student_id': f'template-student-{number}', 'code': TEMPLATE})
        manifest.append({'submission_id': identifier, 'assignment_id': 'sum',
                         'family_id': identifier, 'split': 'tune' if number < 2 else 'evaluation',
                         'parent_id': None, 'transformation': 'template_only',
                         'origin': 'synthetic:independent authorised template'})
    # другое задание участвует в проверке фильтрации, но не в оценке качества
    submissions.append({**submissions[0], 'submission_id': 'foreign-0', 'student_id': 'foreign-student',
                        'assignment_id': 'count', 'code': 'print(len([1, 2, 3]))\n'})
    manifest.append({'submission_id': 'foreign-0', 'assignment_id': 'count', 'family_id': 'foreign',
                     'split': 'evaluation', 'parent_id': None, 'transformation': 'original',
                     'origin': 'synthetic:independent count example'})
    info = {row['submission_id']: row for row in manifest}
    pairs = []
    for left, right in combinations(submissions, 2):
        a, b = info[left['submission_id']], info[right['submission_id']]
        if (a['split'] != b['split'] or a['assignment_id'] != b['assignment_id']
                or left['student_id'] == right['student_id']):
            continue
        related = a['family_id'] == b['family_id']
        # для независимых семей берём исходники, а производные используем для положительных пар
        if not related and (a['transformation'] not in ('original', 'template_only')
                            or b['transformation'] not in ('original', 'template_only')):
            continue
        pairs.append({'left_id': left['submission_id'], 'right_id': right['submission_id'],
                      'split': a['split'], 'derivation_relation': related,
                      'template_only': not related and ('template_only' in (a['transformation'], b['transformation']))})
    random.Random(SEED).shuffle(pairs)
    write_jsonl(data / 'corpus.jsonl', submissions)
    write_jsonl(data / 'manifest.jsonl', manifest)
    write_jsonl(data / 'pairs.jsonl', pairs)
    assignments = [
        {'assignment_id': 'sum', 'title': 'Сумма чисел', 'requirements': ['Посчитать сумму.'],
         'template_text': '', 'template_code': TEMPLATE},
        {'assignment_id': 'count', 'title': 'Количество элементов', 'requirements': ['Посчитать элементы.'],
         'template_text': '', 'template_code': ''},
    ]
    (data / 'similarity_assignments.json').write_text(json.dumps(assignments, ensure_ascii=False, indent=2) + '\n')
    changed = json.loads(json.dumps(assignments))
    changed[0]['template_code'] += 'print(sum(values))\n'
    (data / 'assignments_new_template.json').write_text(json.dumps(changed, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'submissions': len(submissions), 'pairs': len(pairs), 'seed': SEED,
                      'template_only_pairs': sum(row['template_only'] for row in pairs)}))


if __name__ == '__main__':
    main()
