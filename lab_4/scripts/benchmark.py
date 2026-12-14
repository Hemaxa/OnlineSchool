# время пакета измеряется вместе с записью состояний и закрытием пула

import argparse
import asyncio
from contextlib import closing
from dataclasses import asdict
import json
from pathlib import Path
import platform
import sqlite3
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from online_school.journal import Journal
from online_school.parsing import parse_assignments, parse_submission
from online_school.plugins import registry
from online_school.policy import RetryPolicy
from online_school.runner import Runner


def measure(path: Path, mixed: bool, policy: RetryPolicy) -> dict:
    assignment, = parse_assignments(Path("data/assignments.json").read_text(encoding="utf-8"))
    rows = Path("data/failures.jsonl").read_text(encoding="utf-8").splitlines()
    submissions = [parse_submission(row) for row in rows]
    plugin = registry()["unstable"]
    batch = uuid4().hex
    with closing(Journal(path)) as journal:
        for submission in submissions:
            journal.add(submission)
        jobs = [
            journal.enqueue(submissions[i % len(rows) if mixed else 0], assignment, "unstable",
                            plugin.version, policy, str(i), batch)
            for i in range(20)
        ]
        runner = Runner(journal, concurrency=3)
        start = perf_counter()
        asyncio.run(runner.run(jobs))
        elapsed = perf_counter() - start
        summary = journal.diagnostics()["summary"]
        reports = journal.db.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
        if reports != summary["statuses"]["succeeded"]:
            raise ValueError("Число отчётов отличается от числа завершённых заданий.")
        return {"wall_seconds": elapsed, "jobs_per_second": len(jobs) / elapsed, "reports": reports, **summary}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("docs/benchmark.json"))
    args = parser.parse_args()
    policy = RetryPolicy.load(Path("config/demo.json"))
    results = {
        "python": platform.python_version(), "platform": platform.platform(),
        "sqlite": sqlite3.sqlite_version, "policy": asdict(policy), "concurrency_limit": 3,
        "analyzer": "unstable", "repeats": 3, "experiments": [],
    }
    with TemporaryDirectory() as folder:
        for name in ("normal", "mixed"):
            runs = [measure(Path(folder) / f"{name}-{i}.sqlite3", name == "mixed", policy) for i in range(3)]
            results["experiments"].append({
                "name": name, "runs": runs, "median_seconds": median(row["wall_seconds"] for row in runs),
                "median_jobs_per_second": median(row["jobs_per_second"] for row in runs),
            })
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
