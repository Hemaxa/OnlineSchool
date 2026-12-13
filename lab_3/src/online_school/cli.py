# запуск пакета заданий с выводом итоговых статусов в JSON

import argparse
import asyncio
from dataclasses import asdict
import json
from math import isfinite
from pathlib import Path

from online_school.adapters import ANALYZERS, SlowAdapter, SyncAdapter
from online_school.errors import SchoolError
from online_school.intake import IntakeService, import_submissions
from online_school.jobs import JobRepository, Status
from online_school.memory import MemoryRepository
from online_school.parsing import parse_assignments
from online_school.repositories import InMemoryAssignmentRepository
from online_school.runner import JobRunner
from online_school.sources import JsonlSource


def add_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--analyzer", choices=[*ANALYZERS, "slow"], default="length")
    parser.add_argument("--concurrency-limit", type=int, default=3)
    parser.add_argument("--queue-limit", type=int, default=20)
    parser.add_argument("--timeout", type=float, default=10)
    parser.add_argument("--delay", type=float, default=1, help="задержка slow в секундах")


def run_batch(
    args: argparse.Namespace, repository: JobRepository, assignments: InMemoryAssignmentRepository,
    requests: list[tuple[str, str]],
) -> dict:
    adapter = SlowAdapter(args.delay) if args.analyzer == "slow" else SyncAdapter(args.analyzer)
    runner = JobRunner(repository, assignments, adapter, concurrency_limit=args.concurrency_limit,
                       queue_limit=args.queue_limit)
    job_ids = []
    errors = []
    for submission_id, key in requests:
        try:
            job = runner.submit(submission_id, key, args.timeout)
            job_ids.append(job.job_id)
        except SchoolError as error:
            errors.append({"submission_id": submission_id, **error.to_dict()})
    asyncio.run(runner.run())
    return {"jobs": [asdict(repository.get_job(job_id)) for job_id in job_ids], "errors": errors}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Анализ пакета сдач")
    parser.add_argument("file", type=Path)
    parser.add_argument("--assignments", type=Path, default=Path("data/assignments.json"))
    add_options(parser)
    args = parser.parse_args(argv)
    if args.concurrency_limit < 1 or args.queue_limit < 1:
        parser.error("лимиты должны быть положительными")
    if args.delay < 0 or not isfinite(args.delay):
        parser.error("некорректная задержка")
    try:
        assignments = InMemoryAssignmentRepository(parse_assignments(args.assignments.read_text(encoding="utf-8")))
        repository = MemoryRepository()
        with JsonlSource(args.file) as source:
            result = import_submissions(source, IntakeService(repository, assignments))
        requests = [(s.submission_id, s.submission_id) for s in repository.all()]
        output = run_batch(args, repository, assignments, requests)
        output["errors"].extend(result.errors)
        print(json.dumps(output, ensure_ascii=False))
        return int(bool(output["errors"]) or any(job["status"] != Status.SUCCEEDED for job in output["jobs"]))
    except (SchoolError, OSError, UnicodeError) as error:
        detail = error.to_dict() if isinstance(error, SchoolError) else {"code": "file_error", "message": str(error)}
        print(json.dumps(detail, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
