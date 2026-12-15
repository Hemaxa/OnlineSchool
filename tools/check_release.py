# сверка тегов, примеров и установочных пакетов с исходниками

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=ROOT)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def verify_lab(number: int) -> None:
    tag = f"lab-{number}"
    ref = f"refs/tags/{tag}"
    folder = "" if number == 1 else f"lab_{number}/"
    files = set(git("ls-tree", "-r", "--name-only", ref).decode().splitlines())
    for name in ("README.md", "REPORT.md", "AI_USAGE.md", "pyproject.toml", "src/online_school/__init__.py"):
        require(folder + name in files, f"{tag} — отсутствует {folder}{name}")
    require(any(name.startswith(folder + "tests/test_") for name in files), f"{tag} — нет тестов")
    history = ref if number == 1 else f"refs/tags/lab-{number - 1}..{ref}"
    subjects = git("log", "--format=%s", history).decode().splitlines()
    require(subjects[0].endswith(tag), f"{tag} — неверный суффикс итогового коммита")
    require(sum(s.endswith("stage-a") for s in subjects) == 1, f"{tag} — проверьте отметку этапа А")
    print(f"{tag} — комплект и этапы проверены")


def verify_examples() -> None:
    paths = sorted(ROOT.glob("lab_*/data/*.jsonl"))
    for path in paths:
        name = path.relative_to(ROOT)
        require(path.stat().st_size > 0, f"{name} — пустой файл")
        with path.open(encoding="utf-8") as lines:
            for number, line in enumerate(lines, 1):
                # в двух учебных файлах первая строка испорчена намеренно
                if path.name == "invalid_submissions.jsonl" and number == 1:
                    require(line.rstrip() == "{broken", f"{name}:1 — изменён пример ошибки JSON")
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    raise SystemExit(f"{name}:{number} — ожидается один объект JSON на строку") from None
                require(isinstance(record, dict), f"{name}:{number} — ожидается объект JSON")
    print(f"Проверено файлов JSONL: {len(paths)}.")


def verify_wheel(tag: str | None = None) -> None:
    root = ROOT / "lab_4"

    def read(path: str) -> bytes:
        if tag:
            return git("show", f"refs/tags/{tag}:lab_4/{path}")
        return (root / path).read_bytes()

    digest, filename = read("release/SHA256SUMS").decode().split()
    data = read("release/" + filename)
    require(sha256(data).hexdigest() == digest, "Не совпадает контрольная сумма wheel.")
    protocol = json.loads(read("docs/verification.json"))
    require((protocol["wheel"], protocol["sha256"]) == (filename, digest),
            "Протокол проверки относится к другой сборке.")
    if tag:
        paths = git("ls-tree", "-r", "--name-only", f"refs/tags/{tag}:lab_4/src/online_school")
        modules = {"online_school/" + p for p in paths.decode().splitlines() if p.endswith(".py")}
    else:
        modules = {p.relative_to(root / "src").as_posix() for p in (root / "src/online_school").rglob("*.py")}
    with ZipFile(BytesIO(data)) as wheel:
        packaged = {name for name in wheel.namelist() if name.endswith(".py")}
        require(packaged == modules, f"Различается набор модулей: {sorted(packaged ^ modules)}")
        for path in sorted(modules):
            require(wheel.read(path) == read("src/" + path), f"Отличается {path}")
    print(f"{tag or 'Рабочая копия'} — хеш, протокол и содержимое wheel проверены")


if __name__ == "__main__":
    verify_examples()
    verify_wheel()
    for index in range(1, 5):
        verify_lab(index)
    require(git("rev-parse", "refs/tags/release-1.0^{}") == git("rev-parse", "refs/tags/lab-4^{}"),
            "Теги lab-4 и release-1.0 указывают на разные коммиты.")
    verify_wheel("release-1.0")
