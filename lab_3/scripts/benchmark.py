# сравнение одного набора сдач без затрат на базу данных и вывод CLI

import argparse
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import platform
from statistics import median
from time import perf_counter, sleep

from online_school.adapters import analyze_sync
from online_school.models import Assignment
from online_school.parsing import parse_assignments, parse_submission


def dataset(size: int, lines: int) -> list[str]:
    source = Path("data/submissions.jsonl").read_text(encoding="utf-8").splitlines()
    rows = []
    for index in range(size):
        row = json.loads(source[index % len(source)])
        row.update(submission_id=f"bench-{index}", student_id=f"student-{index}")
        row["code"] += "".join(f"value_{i} = sum(numbers) + {i + index}\n" for i in range(lines))
        rows.append(json.dumps(row, ensure_ascii=False))
    return rows


def process(item: tuple[str, Assignment, float, str]) -> dict:
    raw, assignment, delay, analyzer_id = item
    if delay:
        # имитируем ожидание следующего ответа источника
        sleep(delay)
    return asdict(analyze_sync(parse_submission(raw), assignment, analyzer_id))


def measure(items: list[tuple], mode: str, workers: int) -> dict:
    results = []
    errors = 0
    start = perf_counter()
    if mode == "sequential":
        for item in items:
            try:
                results.append(process(item))
            except Exception:
                errors += 1
    else:
        factory = ThreadPoolExecutor if mode == "threads" else ProcessPoolExecutor
        with factory(max_workers=workers) as pool:
            futures = [pool.submit(process, item) for item in items]
            for future in futures:
                try:
                    results.append(future.result())
                except Exception:
                    errors += 1
    wall = perf_counter() - start
    digest = sha256(json.dumps(results, sort_keys=True).encode()).hexdigest()
    return {"wall_seconds": wall, "throughput": len(results) / wall, "errors": errors, "digest": digest}


def main() -> None:
    parser = argparse.ArgumentParser(description="Сравнение времени обработки одного пакета")
    parser.add_argument("--size", type=int, default=20)
    parser.add_argument("--lines", type=int, default=240)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path, default=Path("docs/benchmark.json"))
    args = parser.parse_args()
    if min(args.size, args.lines, args.workers, args.repeats) < 1:
        parser.error("размеры и число повторов должны быть положительными")
    assignment, = parse_assignments(Path("data/assignments.json").read_text(encoding="utf-8"))
    data = dataset(args.size, args.lines)
    output = {
        "python": platform.python_version(), "platform": platform.platform(),
        "size": args.size, "extra_lines": args.lines, "workers": args.workers, "repeats": args.repeats,
        "input_sha256": sha256("\n".join(data).encode()).hexdigest(), "measurements": [],
    }
    for analyzer, delay, concurrent in (("length", 0.02, "threads"), ("features", 0, "processes")):
        items = [(raw, assignment, delay, analyzer) for raw in data]
        digests = set()
        for mode in ("sequential", concurrent):
            runs = [measure(items, mode, args.workers) for _ in range(args.repeats)]
            digests.update(row.pop("digest") for row in runs)
            result = {
                "analyzer": analyzer, "delay_seconds": delay, "mode": mode, "runs": runs,
                "median_wall_seconds": median(row["wall_seconds"] for row in runs),
                "median_throughput": median(row["throughput"] for row in runs),
                "errors": sum(row["errors"] for row in runs),
            }
            output["measurements"].append(result)
            print(analyzer, mode, result["median_wall_seconds"], result["median_throughput"], result["errors"])
        if len(digests) != 1:
            raise ValueError(f"Результаты {analyzer} различаются между запусками.")
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
