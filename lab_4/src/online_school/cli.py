# команды чтения не меняют состояние незавершённых попыток

import argparse
import asyncio
from dataclasses import asdict
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

from online_school.backup import copy_database
from online_school.errors import NotFoundError, QueueFullError, SchoolError
from online_school.intake import IntakeService, import_submissions
from online_school.journal import Job, Journal, open_journal
from online_school.parsing import parse_assignments
from online_school.plugins import registry
from online_school.policy import RetryPolicy
from online_school.repositories import InMemoryAssignmentRepository
from online_school.review import OUTCOMES, decide, history, student_view
from online_school.runner import Runner
from online_school.sources import JsonlSource


def lookup_args(parser: argparse.ArgumentParser) -> None:
    lookup = parser.add_mutually_exclusive_group(required=True)
    lookup.add_argument("job_id", nargs="?")
    lookup.add_argument("--key")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Анализ работ и восстановление после сбоев")
    parser.add_argument("--db", type=Path, default=Path("release.sqlite3"))
    commands = parser.add_subparsers(dest="command", required=True)
    submit = commands.add_parser("submit", help="принять сдачи из JSONL")
    submit.add_argument("file", type=Path)
    analyze = commands.add_parser("analyze", help="запустить анализ")
    recover = commands.add_parser("recover", help="продолжить незавершённые попытки")
    for command in (submit, analyze):
        command.add_argument("--assignments", type=Path, default=Path("data/assignments.json"))
    for command in (analyze, recover):
        command.add_argument("--concurrency-limit", type=int, default=3)
    analyze.add_argument("submission_ids", nargs="+", metavar="submission_id")
    analyze.add_argument("--key", "--idempotency-key", action="append", required=True)
    analyze.add_argument("--analyzer", choices=registry(), default="template")
    analyze.add_argument("--config", type=Path, help="файл JSON с параметрами повторов")
    analyze.add_argument("--queue-limit", type=int, default=20)
    analyze.add_argument("--crash", choices=["before-save", "after-save"], help="демонстрация аварийного выхода")
    lookup_args(commands.add_parser("status", help="показать состояние задания"))
    lookup_args(commands.add_parser("report", help="показать отчёт с основаниями"))
    decision = commands.add_parser("decide", help="сохранить ручное решение преподавателя")
    lookup_args(decision)
    decision.add_argument("--teacher-id", required=True)
    decision.add_argument("--outcome", choices=OUTCOMES, required=True)
    decision.add_argument("--rationale", default="")
    decision.add_argument("--feedback", default="")
    lookup_args(commands.add_parser("history", help="история решений по отчёту"))
    student = commands.add_parser("student", help="показать отчёт и открытый комментарий студенту")
    lookup_args(student)
    student.add_argument("--student-id", required=True)
    diag = commands.add_parser("diagnostics", help="вывести журнал и сводку")
    diag.add_argument("--jsonl", action="store_true", help="вывести по строке на событие")
    commands.add_parser("backup", help="сохранить снимок базы").add_argument("target", type=Path)
    commands.add_parser("restore", help="восстановить в новую базу").add_argument("source", type=Path)
    args = parser.parse_args(argv)
    if args.command in ("analyze", "recover") and not 1 <= args.concurrency_limit <= 32:
        parser.error("число исполнителей должно быть от 1 до 32")
    if args.command == "analyze":
        if len(args.key) != len(args.submission_ids):
            parser.error("нужен один --key на каждую сдачу")
        if args.queue_limit < 1:
            parser.error("лимит очереди должен быть положительным")
        if args.crash and len(args.key) != 1:
            parser.error("аварийная остановка демонстрируется на одном задании")
    return args


def enqueue(args: argparse.Namespace, store: Journal, assignments: InMemoryAssignmentRepository) -> tuple[list[Job], list]:
    policy = RetryPolicy.load(args.config)
    plugin = registry()[args.analyzer]
    correlation_id = uuid4().hex
    jobs = {}
    errors = []
    waiting = 0
    for submission_id, key in zip(args.submission_ids, args.key, strict=True):
        try:
            submission = store.get(submission_id)
            if submission is None:
                raise NotFoundError("Сдача не найдена.", "submission_id")
            assignment = assignments.get(submission.assignment_id)
            if assignment is None:
                raise NotFoundError("Не найдены условия задания.", "assignment_id")
            old = store.by_key(key)
            needs_slot = old is None or (old.job_id not in jobs and old.unfinished)
            if waiting >= args.queue_limit and needs_slot:
                raise QueueFullError("В очереди нет места.", "queue_limit")
            job = store.enqueue(submission, assignment, args.analyzer, plugin.version, policy, key, correlation_id)
            if job.job_id not in jobs and job.unfinished:
                waiting += 1
            jobs[job.job_id] = job
        except SchoolError as error:
            errors.append({"submission_id": submission_id, **error.to_dict()})
    return list(jobs.values()), errors


def run_batch(args: argparse.Namespace, store: Journal, jobs: list[Job], errors: list) -> tuple[dict, int]:
    def crash(point: str) -> None:
        if getattr(args, "crash", None) == point:
            # только явный флаг демонстрации в CLI завершает процесс без очистки
            os._exit(75)

    runner = Runner(store, concurrency=args.concurrency_limit, checkpoint=crash)
    completed = asyncio.run(runner.run(jobs))
    failed = bool(errors) or any(job.status != "succeeded" for job in completed)
    return {"jobs": [job.public() for job in completed], "errors": errors}, int(failed)


def lookup(args: argparse.Namespace, store: Journal) -> Job:
    if args.key is None:
        return store.job(args.job_id)
    job = store.by_key(args.key)
    if job is None:
        raise NotFoundError("Ключ не найден.", "idempotency_key")
    return job


def execute(args: argparse.Namespace, store: Journal) -> tuple[dict, int]:
    if args.command in ("submit", "analyze"):
        raw = args.assignments.read_text(encoding="utf-8")
        assignments = InMemoryAssignmentRepository(parse_assignments(raw))
        if args.command == "analyze":
            return run_batch(args, store, *enqueue(args, store, assignments))
        with JsonlSource(args.file) as source:
            result = import_submissions(source, IntakeService(store, assignments))
        return result.to_dict(), int(bool(result.errors))
    if args.command == "recover":
        return run_batch(args, store, store.pending(), [])
    if args.command == "diagnostics":
        return store.diagnostics(), 0
    job = lookup(args, store)
    if args.command == "status":
        return job.public(), 0
    if args.command == "decide":
        decision = decide(store, job, args.teacher_id, args.outcome, args.rationale, args.feedback)
        return asdict(decision), 0
    if args.command == "history":
        return {"decisions": history(store, job)}, 0
    if args.command == "student":
        return student_view(store, job, args.student_id), 0
    report = store.report(job)
    submission = store.get(job.submission_id)
    return {**report, "ai_declaration": asdict(submission.ai_declaration)}, 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if args.command in ("backup", "restore"):
            if args.command == "backup":
                copy_database(args.db, args.target)
            else:
                copy_database(args.source, args.db)
            output, code = {"operation": args.command, "status": "succeeded"}, 0
        else:
            with open_journal(args.db, worker=args.command in ("analyze", "recover")) as store:
                output, code = execute(args, store)
    except KeyboardInterrupt:
        output, code = {"code": "cancelled"}, 130
    except SchoolError as error:
        output, code = error.to_dict(), 1
    except (OSError, UnicodeError, sqlite3.Error) as error:
        kind = "storage_error" if isinstance(error, sqlite3.Error) else "file_error"
        output, code = {"code": kind}, 1
    if args.command == "diagnostics" and args.jsonl and code == 0:
        for event in output["events"]:
            print(json.dumps(event))
        print(json.dumps({"summary": output["summary"]}))
    else:
        print(json.dumps(output, ensure_ascii=False))
    return code
