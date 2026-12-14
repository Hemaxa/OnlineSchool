# проверяем установку wheel вне каталога исходников и сохраняем фактические команды

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
from tempfile import TemporaryDirectory
import venv


ROOT = Path(__file__).resolve().parents[1]


def verify(folder: Path) -> dict:
    wheel, = (ROOT / "release").glob("*.whl")
    digest = sha256(wheel.read_bytes()).hexdigest()
    if (ROOT / "release/SHA256SUMS").read_text().split() != [digest, wheel.name]:
        raise ValueError("Контрольная сумма wheel не совпадает.")
    shutil.copy2(wheel, folder)
    for name in ("data", "config", "tests"):
        shutil.copytree(ROOT / name, folder / name, ignore=shutil.ignore_patterns("__pycache__"))
    environment = folder / ".venv"
    venv.create(environment, with_pip=True)
    env = os.environ.copy()
    for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
        env.pop(name, None)
    binary = environment / ("Scripts" if os.name == "nt" else "bin")
    env["PATH"] = os.pathsep.join([str(binary), env["PATH"]])
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["PIP_NO_CACHE_DIR"] = "1"
    commands = []

    def run(*args: str, expected: int = 0) -> str:
        result = subprocess.run(args, cwd=folder, env=env, text=True, capture_output=True, timeout=120)
        commands.append({"command": shlex.join(args), "exit_code": result.returncode})
        if result.returncode != expected:
            raise RuntimeError(f"Ошибка запуска {args[0]} — {result.stderr} {result.stdout}")
        return result.stdout.strip() or result.stderr.strip()

    run("python", "-m", "pip", "install", "--no-index", "--no-deps", wheel.name)
    check = run("python", "-m", "pip", "check")
    package = Path(run("python", "-c", "import online_school; print(online_school.__file__)"))
    if not package.resolve().is_relative_to(environment.resolve()):
        raise RuntimeError("Пакет импортирован вне нового окружения.")
    tests = run("python", "-W", "error", "-m", "unittest", "discover", "-s", "tests", "-q")
    total = int(re.search(r"Ran (\d+) tests?", tests).group(1))
    if not total or "OK" not in tests:
        raise RuntimeError(tests)

    def cli(*args: str, expected: int = 0) -> dict:
        text = run("online-school-lab4", *args, expected=expected)
        return json.loads(text) if text else {}

    imported = cli("submit", "data/submissions.jsonl")
    cli("analyze", "sub-003", "--key", "work")
    report = cli("report", "--key", "work")
    cli("decide", "--key", "work", "--teacher-id", "teacher-1", "--outcome", "no_issue",
        "--feedback", "Работа принята.")
    student = cli("student", "--key", "work", "--student-id", "student-002")
    if student["decision"]["outcome"] != "no_issue" or report["report_id"] != student["report"]["report_id"]:
        raise RuntimeError("Не совпадают результаты разбора.")
    recovered = {}
    for point in ("before-save", "after-save"):
        cli("analyze", "sub-001", "--key", point, "--crash", point, expected=75)
        job, = cli("recover")["jobs"]
        recovered[point] = job["attempt_no"]
    if recovered != {"before-save": 2, "after-save": 1}:
        raise RuntimeError("Не совпало число попыток при восстановлении.")
    cli("backup", "copy.sqlite3")
    cli("--db", "restored.sqlite3", "restore", "copy.sqlite3")
    restored = cli("--db", "restored.sqlite3", "report", "--key", "work")
    if restored != report:
        raise RuntimeError("Копия отчёта отличается от оригинала.")
    return {
        "check": "automated", "python": platform.python_version(), "platform": platform.platform(),
        "wheel": wheel.name, "sha256": digest, "installed_in_clean_venv": True,
        "pip_check": check, "tests_passed": total, "import": imported, "recovery_attempts": recovered,
        "student_feedback": student["decision"]["feedback"], "restored_report_equal": True, "commands": commands,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("verification.json"))
    args = parser.parse_args()
    with TemporaryDirectory() as directory:
        result = verify(Path(directory))
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Пройдено тестов: {result['tests_passed']}. Результаты записаны в {args.output}.")


if __name__ == "__main__":
    main()
