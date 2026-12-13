# каждая команда открывает базу заново и возвращает один JSON-объект

import argparse
import asyncio
from dataclasses import asdict
import json
from math import isfinite
from pathlib import Path
import sqlite3

from online_school.adapters import ANALYZERS, SlowAdapter, SyncAdapter
from online_school.errors import NotFoundError, SchoolError, StateError
from online_school.intake import IntakeService, import_submissions
from online_school.jobs import JobRepository, Status
from online_school.parsing import parse_assignments
from online_school.repositories import InMemoryAssignmentRepository
from online_school.runner import JobRunner
from online_school.sources import JsonlSource
from online_school.sqlite_repository import SQLiteRepository, open_repository


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Анализ учебных работ")
    parser.add_argument("--db", type=Path, default=Path("school.sqlite3"))
    commands = parser.add_subparsers(dest="command", required=True)
    submit = commands.add_parser("submit", help="принять сдачи из JSONL")
    submit.add_argument("file", type=Path)
    analyze = commands.add_parser("analyze", help="поставить задания и выполнить пакет")
    for command in (submit, analyze):
        command.add_argument("--assignments", type=Path, default=Path("data/assignments.json"))
    analyze.add_argument("submission_ids", nargs="+", metavar="submission_id")
    analyze.add_argument("--key", "--idempotency-key", action="append", required=True,
                         help="по одному ключу на каждую сдачу в порядке перечисления")
    analyze.add_argument("--analyzer", choices=[*ANALYZERS, "slow"], default="length")
    analyze.add_argument("--concurrency-limit", type=int, default=3)
    analyze.add_argument("--queue-limit", type=int, default=20)
    analyze.add_argument("--timeout", type=float, default=10)
    analyze.add_argument("--delay", type=float, default=1, help="задержка slow в секундах")
    for name, description in (("status", "показать состояние попытки"), ("report", "открыть результат")):
        lookup = commands.add_parser(name, help=description).add_mutually_exclusive_group(required=True)
        lookup.add_argument("job_id", nargs="?")
        lookup.add_argument("--key")
    args = parser.parse_args(argv)
    if args.command == "analyze":
        if len(args.key) != len(args.submission_ids):
            parser.error("для каждой сдачи нужен свой --key")
        if args.concurrency_limit < 1 or args.queue_limit < 1:
            parser.error("лимиты должны быть положительными")
        if args.delay < 0 or not isfinite(args.delay):
            parser.error("некорректная задержка")
        if args.timeout <= 0 or not isfinite(args.timeout):
            parser.error("нужен положительный тайм-аут")
    return args


def run_batch(
    args: argparse.Namespace, repository: JobRepository, assignments: InMemoryAssignmentRepository,
) -> tuple[dict, int]:
    adapter = SlowAdapter(args.delay) if args.analyzer == "slow" else SyncAdapter(args.analyzer)
    runner = JobRunner(repository, assignments, adapter, concurrency_limit=args.concurrency_limit,
                       queue_limit=args.queue_limit)
    job_ids = []
    errors = []
    for submission_id, key in zip(args.submission_ids, args.key, strict=True):
        try:
            job = runner.submit(submission_id, key, args.timeout)
            job_ids.append(job.job_id)
        except SchoolError as error:
            errors.append({"submission_id": submission_id, **error.to_dict()})
    try:
        asyncio.run(runner.run())
    except KeyboardInterrupt:
        # при первом Ctrl+C asyncio уже дождался завершения группы
        code = 130
    else:
        code = 0
    jobs = [asdict(repository.get_job(job_id)) for job_id in job_ids]
    failed = bool(errors) or any(job["status"] != Status.SUCCEEDED for job in jobs)
    return {"jobs": jobs, "errors": errors}, code or int(failed)


def execute(args: argparse.Namespace, repository: SQLiteRepository) -> tuple[dict, int]:
    if args.command in ("submit", "analyze"):
        raw = args.assignments.read_text(encoding="utf-8")
        assignments = InMemoryAssignmentRepository(parse_assignments(raw))
        if args.command == "analyze":
            return run_batch(args, repository, assignments)
        with JsonlSource(args.file) as source:
            result = import_submissions(source, IntakeService(repository, assignments))
        return result.to_dict(), int(bool(result.errors))

    if args.key is not None:
        job = repository.by_key(args.key)
        if job is None:
            raise NotFoundError("Ключ не найден.", "idempotency_key")
    else:
        job = repository.get_job(args.job_id)
    if args.command == "status":
        return asdict(job), 0
    report = repository.get_report(job.job_id)
    if report is None:
        raise StateError(f"Отчёт недоступен. Статус задания — {job.status}.", "status")
    return {"job_id": job.job_id, "config_hash": job.config_hash, **report.to_dict()}, 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        with open_repository(args.db, analyze=args.command == "analyze") as repository:
            output, code = execute(args, repository)
    except SchoolError as error:
        output, code = error.to_dict(), 1
    except (OSError, UnicodeError, sqlite3.Error) as error:
        kind = "storage_error" if isinstance(error, sqlite3.Error) else "file_error"
        output, code = {"code": kind, "message": str(error)}, 1
    print(json.dumps(output, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
