# проверка состава сдачи в самих тегах, включая установочный пакет

from hashlib import sha256
from io import BytesIO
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


def verify_wheel() -> None:
    ref = "refs/tags/release-1.0"
    require(git("rev-parse", ref + "^{}") == git("rev-parse", "refs/tags/lab-4^{}"),
            "Теги lab-4 и release-1.0 указывают на разные коммиты.")
    prefix = f"{ref}:lab_4/"
    digest, filename = git("show", prefix + "release/SHA256SUMS").decode().split()
    data = git("show", prefix + "release/" + filename)
    require(sha256(data).hexdigest() == digest, "Не совпадает контрольная сумма wheel.")
    files = git("ls-tree", "-r", "--name-only", ref, "lab_4/src/online_school").decode().splitlines()
    with ZipFile(BytesIO(data)) as wheel:
        for path in files:
            if path.endswith(".py"):
                source = git("show", f"{ref}:{path}")
                require(wheel.read(path.removeprefix("lab_4/src/")) == source, f"Отличается {path}")
    print("release-1.0 — хеш wheel и содержимое модулей проверены")


if __name__ == "__main__":
    for index in range(1, 5):
        verify_lab(index)
    verify_wheel()
