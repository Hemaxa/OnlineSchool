# проверка единого стиля комментариев во всех лабораторных

import ast
from io import StringIO
from pathlib import Path
import tokenize


ROOT = Path(__file__).resolve().parents[1]
SKIP = {".venv", ".git", "__pycache__", "build", "dist"}


def check_comments(source: str) -> list[tuple[int, str]]:
    problems = []
    previous = None
    for token in tokenize.generate_tokens(StringIO(source).readline):
        if token.type != tokenize.COMMENT:
            continue
        line, column = token.start
        prefix = token.line[:column]
        if not token.string.startswith("# ") or not token.string[2:3].islower():
            problems.append((line, "после # нужны пробел и строчная буква"))
        if prefix.strip() and not prefix.endswith("  "):
            problems.append((line, "перед комментарием после кода нужны два пробела"))
        if previous == line - 1 and not prefix.strip():
            problems.append((line, "объедините пояснение в одну строку"))
        previous = line if not prefix.strip() else None

    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            problems.append((node.lineno, "для пояснения используйте однострочный комментарий через #"))
    return problems


def main() -> int:
    files = 0
    total = 0
    for path in sorted(ROOT.rglob("*.py")):
        relative = path.relative_to(ROOT)
        if any(part in SKIP or part.endswith(".egg-info") for part in relative.parts):
            continue
        files += 1
        for line, message in check_comments(path.read_text(encoding="utf-8")):
            print(f"{relative}:{line}: {message}")
            total += 1
    print(f"Проверено файлов: {files}. Нарушений: {total}.")
    return int(bool(total))


if __name__ == "__main__":
    raise SystemExit(main())
