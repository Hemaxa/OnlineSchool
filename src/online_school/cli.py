"""CLI отвечает только за аргументы, файлы и JSON-вывод."""

import argparse
import json
from pathlib import Path

from online_school.errors import SchoolError
from online_school.intake import IntakeService, import_submissions
from online_school.parsing import parse_assignments
from online_school.repositories import InMemoryAssignmentRepository, InMemorySubmissionRepository


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ЛР 1: приём лабораторных работ")
    commands = parser.add_subparsers(dest="command", required=True)
    importer = commands.add_parser("import", help="Импортировать JSONL-файл")
    importer.add_argument("file", type=Path)
    importer.add_argument("--assignments", type=Path, default=Path("data/assignments.json"))
    args = parser.parse_args(argv)
    try:
        assignments = InMemoryAssignmentRepository(
            parse_assignments(args.assignments.read_text(encoding="utf-8"))
        )
        submissions = InMemorySubmissionRepository()
        service = IntakeService(submissions, assignments)
        with args.file.open(encoding="utf-8") as source:
            report = import_submissions(source, service)
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        return 1 if report.errors else 0
    except (SchoolError, OSError, UnicodeError) as error:
        detail = error.to_dict() if isinstance(error, SchoolError) else {
            "code": "file_error", "field": None, "message": str(error),
        }
        print(json.dumps({"accepted": 0, "duplicate": 0, "errors": [detail]}, ensure_ascii=False, indent=2))
        return 1
