# сохранение воспроизводимой оценки обоих методов на фиксированном корпусе

import argparse
from hashlib import sha256
import json
from pathlib import Path
from online_school.evaluation import evaluate, read_records
from online_school.parsing import parse_assignments
from online_school.pipeline import iter_features
from online_school.similarity_models import configuration_hash
from online_school.sources import JsonlSource


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--assignments', type=Path, default=Path('data/similarity_assignments.json'))
    parser.add_argument('--output', type=Path, default=Path('docs/quality.json'))
    args = parser.parse_args()
    assignments = parse_assignments(args.assignments.read_text(encoding='utf-8'))
    errors = []
    with JsonlSource('data/corpus.jsonl') as source:
        index = list(iter_features(source, assignments, errors))
    if errors:
        raise ValueError(errors)
    report = evaluate(index, read_records(Path('data/manifest.jsonl')), read_records(Path('data/pairs.jsonl')), configuration_hash(assignments))
    report['input_hashes'] = {name: sha256(Path('data', name).read_bytes()).hexdigest()
                              for name in ('corpus.jsonl', 'manifest.jsonl', 'pairs.jsonl')}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({method: {key: value for key, value in data.items() if key not in ('pairs', 'mistakes_or_abstentions')}
                      for method, data in report['methods'].items()}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
