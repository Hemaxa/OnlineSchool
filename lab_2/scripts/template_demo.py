# демонстрация нового шаблона и контроль ошибки при полном отключении шаблонов

from dataclasses import replace
import json
from pathlib import Path
from online_school.comparison import compare_pair
from online_school.evaluation import evaluate, read_records
from online_school.parsing import parse_assignments
from online_school.pipeline import iter_features
from online_school.similarity_models import configuration_hash
from online_school.sources import JsonlSource


def main() -> None:
    original = parse_assignments(Path('data/similarity_assignments.json').read_text(encoding='utf-8'))
    updated = parse_assignments(Path('data/assignments_new_template.json').read_text(encoding='utf-8'))
    disabled = tuple(replace(item, template_code='') for item in original)
    results = {}
    for name, assignments in [('original', original), ('new_template', updated), ('without_template_control', disabled)]:
        errors = []
        with JsonlSource('data/corpus.jsonl') as source:
            index = list(iter_features(source, assignments, errors))
        if errors:
            raise ValueError(errors)
        by_id = {item.submission.submission_id: item for item in index}
        config = configuration_hash(assignments)
        results[name] = {
            'config_hash': config,
            'copy_pair': compare_pair(by_id['f1-v0'], by_id['f1-v1'], 'token', config).to_dict(),
            'template_pair': compare_pair(by_id['template-2'], by_id['template-3'], 'token', config, 0.07).to_dict(),
        }
        if name == 'without_template_control':
            report = evaluate(index, read_records(Path('data/manifest.jsonl')), read_records(Path('data/pairs.jsonl')), config)
            Path('docs/quality_without_template.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    Path('docs/template_demo.json').write_text(json.dumps(results, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({key: {'config_hash': value['config_hash'],
                           'copy_score': value['copy_pair']['score'],
                           'template_score': value['template_pair']['score']}
                      for key, value in results.items()}, indent=2))


if __name__ == '__main__':
    main()
