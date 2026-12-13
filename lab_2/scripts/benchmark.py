# последовательные замеры полного индекса и top-k с отдельным профилем

import argparse
import cProfile
import gc
import json
from pathlib import Path
import platform
import pstats
import random
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
import tracemalloc
from online_school.comparison import top_candidates
from online_school.features import FeatureBuilder
from online_school.parsing import parse_assignments
from online_school.pipeline import iter_features
from online_school.similarity_models import configuration_hash
from online_school.sources import JsonlSource

SEED = 20261213


def process(path: Path, assignments: tuple, builder: FeatureBuilder) -> dict:
    errors = []
    with JsonlSource(path) as source:
        index = list(iter_features(source, assignments, errors, builder))
    if errors:
        raise ValueError(errors)
    config = configuration_hash(assignments)
    query = index[0].submission
    comparisons = sum(item.submission.assignment_id == query.assignment_id
                      and item.submission.student_id != query.student_id for item in index)
    for method in ('token', 'ast'):
        top_candidates(index, query.submission_id, method, config)
    return {'indexed': len(index), 'comparisons_per_method': comparisons,
            'feature_entries': sum(len(item.token.values) + len(item.ast.values) for item in index),
            'cache_hits': builder.hits, 'cache_misses': builder.misses}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=Path('docs/performance_before.json'))
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--sizes', type=int, nargs='+', default=[100, 1000, 5000])
    parser.add_argument('--profile', action='store_true')
    parser.add_argument('--cache-size', type=int, default=128)
    args = parser.parse_args()
    if args.repeats < 3 or any(size < 1 for size in args.sizes):
        parser.error('нужно минимум три повтора и положительные размеры')
    assignments = parse_assignments(Path('data/similarity_assignments.json').read_text(encoding='utf-8'))
    with JsonlSource('data/corpus.jsonl') as source:
        originals = [json.loads(line) for line in source]
    result = {'python': platform.python_version(), 'platform': platform.platform(), 'seed': SEED,
              'repeats': args.repeats, 'cache_size': args.cache_size, 'config_hash': configuration_hash(assignments),
              'workload': 'JSONL read + validate + token/AST index + top-k for one query with both methods',
              'synthetic': 'cyclic 45 example code bodies, fresh student/submission IDs; not quality data',
              'rows': []}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as directory:
        for size in args.sizes:
            path = Path(directory) / 'load.jsonl'
            randomizer = random.Random(SEED)
            with path.open('w', encoding='utf-8') as stream:
                for number in range(size):
                    row = dict(originals[number % len(originals)])
                    row.update(submission_id=f'load-{number}', student_id=f'student-{number}')
                    row['timestamp'] = f'2026-12-01T10:00:{randomizer.randrange(60):02d}+03:00'
                    stream.write(json.dumps(row, ensure_ascii=False) + '\n')
            if args.profile and size == 1000:
                profiler = cProfile.Profile()
                profiler.runcall(process, path, assignments, FeatureBuilder(args.cache_size))
                profile_path = args.output.with_suffix('.profile.txt')
                with profile_path.open('w') as stream:
                    pstats.Stats(profiler, stream=stream).strip_dirs().sort_stats('cumulative').print_stats(30)
            measurements = []
            for repeat in range(args.repeats):
                gc.collect()
                tracemalloc.start()
                started = perf_counter()
                counts = process(path, assignments, FeatureBuilder(args.cache_size))
                elapsed = perf_counter() - started
                current, peak = tracemalloc.get_traced_memory()
                tracemalloc.stop()
                measurements.append({'wall_seconds': elapsed, 'peak_bytes': peak})
                print(f'{size}: {repeat + 1}/{args.repeats}, {elapsed:.3f}s, {peak / 1024**2:.2f} MiB', flush=True)
            result['rows'].append({'size': size, **counts, 'runs': measurements,
                                   'wall_median_seconds': median(row['wall_seconds'] for row in measurements),
                                   'peak_median_bytes': median(row['peak_bytes'] for row in measurements)})
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    main()
