"""CLI отвечает только за аргументы, файлы и JSON-вывод."""

import argparse
import json
from pathlib import Path

from online_school.analysis import AnalysisService
from online_school.config import create_analyzer_registry
from online_school.errors import SchoolError
from online_school.intake import IntakeService, import_submissions
from online_school.parsing import parse_assignments
from online_school.repositories import InMemoryAssignmentRepository, InMemorySubmissionRepository
from online_school.sources import JsonlSource


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ЛР 1: приём лабораторных работ")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("import", "analyze"):
        subparser = commands.add_parser(command, help=f"{command}: обработать JSONL-файл")
        subparser.add_argument("file", type=Path)
        subparser.add_argument("--assignments", type=Path, default=Path("data/assignments.json"))
        if command == "analyze":
            subparser.add_argument("--analyzer", action="append", help="Имя анализатора; можно повторить")
    args = parser.parse_args(argv)
    try:
        assignments = InMemoryAssignmentRepository(
            parse_assignments(args.assignments.read_text(encoding="utf-8"))
        )
        submissions = InMemorySubmissionRepository()
        service = IntakeService(submissions, assignments)
        with JsonlSource(args.file) as source:
            report = import_submissions(source, service)
        output = report.to_dict()
        has_errors = bool(report.errors)
        if args.command == "analyze":
            registry = create_analyzer_registry()
            analysis = AnalysisService(submissions, assignments, registry)
            reports = []
            errors = []
            for submission in submissions.all():
                for analyzer_id in args.analyzer or registry:
                    try:
                        reports.append(analysis.analyze(submission, analyzer_id).to_dict())
                    except SchoolError as error:
                        errors.append({
                            "submission_id": submission.submission_id,
                            "analyzer_id": analyzer_id, **error.to_dict(),
                        })
            output = {"import": output, "reports": reports, "errors": errors}
            has_errors = has_errors or bool(errors)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 1 if has_errors else 0
    except (SchoolError, OSError, UnicodeError) as error:
        detail = error.to_dict() if isinstance(error, SchoolError) else {
            "code": "file_error", "field": None, "message": str(error),
        }
        print(json.dumps({"accepted": 0, "duplicate": 0, "errors": [detail]}, ensure_ascii=False, indent=2))
        return 1
