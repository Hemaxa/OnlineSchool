# интерфейс сравнения и top-k с явной конфигурацией шаблонов

import argparse
import json
from pathlib import Path
from online_school.comparison import METHODS, compare_pair, eligible_pairs, top_candidates
from online_school.errors import SchoolError
from online_school.parsing import parse_assignments
from online_school.pipeline import iter_features
from online_school.similarity_models import configuration_hash
from online_school.sources import JsonlSource


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='ЛР 2: сходство требует ручного разбора')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('compare', 'top'):
        command = commands.add_parser(name)
        command.add_argument('file', type=Path)
        command.add_argument('--assignments', type=Path, default=Path('data/similarity_assignments.json'))
        command.add_argument('--method', choices=METHODS, default='token')
        command.add_argument('--threshold', type=float)
        command.add_argument('--assignment-id')
        if name == 'top':
            command.add_argument('--submission-id', required=True)
            command.add_argument('--top-k', type=int, default=5)
    args = parser.parse_args(argv)
    if args.threshold is not None and not 0 <= args.threshold <= 1:
        parser.error('threshold должен быть от 0 до 1')
    try:
        assignments = parse_assignments(args.assignments.read_text(encoding='utf-8'))
        config_hash = configuration_hash(assignments)
        errors = []
        with JsonlSource(args.file) as source:
            index = list(iter_features(source, assignments, errors))
        if args.assignment_id:
            index = [item for item in index if item.submission.assignment_id == args.assignment_id]
        if args.command == 'top':
            if args.top_k < 1:
                parser.error('top-k должен быть положительным')
            reports = top_candidates(index, args.submission_id, args.method, config_hash, args.top_k, args.threshold)
        else:
            reports = (compare_pair(a, b, args.method, config_hash, args.threshold) for a, b in eligible_pairs(index))
        # пары пишутся по одной строке, чтобы не накапливать квадратичный список отчётов
        for report in reports:
            print(json.dumps({'type': 'pair', **report.to_dict()}, ensure_ascii=False))
        print(json.dumps({'type': 'summary', 'indexed': len(index), 'errors': errors,
                          'config_hash': config_hash, 'analyzer_version': '2.0.0'}, ensure_ascii=False))
        return int(bool(errors))
    except (SchoolError, OSError, UnicodeError) as error:
        detail = error.to_dict() if isinstance(error, SchoolError) else {'code': 'file_error', 'field': None, 'message': str(error)}
        print(json.dumps({'type': 'error', **detail}, ensure_ascii=False))
        return 1
