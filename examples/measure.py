"""Воспроизводимый замер базового решения, без декораторов и плагинов."""

import argparse
import json
from pathlib import Path
import platform
from statistics import median
from time import perf_counter

from online_school.analysis import AnalysisService
from online_school.config import create_analyzer_registry
from online_school.intake import IntakeService, import_submissions
from online_school.parsing import parse_assignments
from online_school.repositories import InMemoryAssignmentRepository, InMemorySubmissionRepository
from online_school.sources import InMemorySource


def measure(size: int, repeats: int) -> dict[str, object]:
    root = Path(__file__).resolve().parents[1]
    assignments = InMemoryAssignmentRepository(
        parse_assignments((root / "data/assignments.json").read_text(encoding="utf-8"))
    )
    original = json.loads((root / "data/submissions.jsonl").read_text(encoding="utf-8").splitlines()[0])
    lines = [json.dumps({**original, "submission_id": f"measure-{i}"}) for i in range(size)]
    # После уникальных сдач добавляем один дубликат и один конфликт.
    lines.append(lines[0])
    lines.append(json.dumps({**original, "submission_id": "measure-0", "code": "print(999)"}))
    import_times = []
    analysis_times = []
    for _ in range(repeats):
        repository = InMemorySubmissionRepository()
        intake = IntakeService(repository, assignments)
        source = InMemorySource(lines)
        started = perf_counter()
        report = import_submissions(source, intake)
        import_times.append(perf_counter() - started)
        registry = create_analyzer_registry()
        analysis = AnalysisService(repository, assignments, registry)
        started = perf_counter()
        for submission in repository.all():
            for analyzer_id in registry:
                analysis.analyze(submission, analyzer_id)
        analysis_times.append(perf_counter() - started)
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "unique_submissions": size,
        "input_lines": len(lines),
        "repeats": repeats,
        "accepted": report.accepted,
        "duplicate": report.duplicate,
        "errors": len(report.errors),
        "analysis_reports_per_repeat": size * len(registry),
        "import_median_ms": round(median(import_times) * 1000, 3),
        "analysis_median_ms": round(median(analysis_times) * 1000, 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Замер импорта и двух анализаторов")
    parser.add_argument("--size", type=int, default=1000)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if args.size < 1 or args.repeats < 1:
        parser.error("size и repeats должны быть положительными")
    print(json.dumps(measure(args.size, args.repeats), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
