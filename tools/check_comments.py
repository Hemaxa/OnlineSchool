# проверка единого стиля комментариев во всех лабораторных

import ast
from io import StringIO
from pathlib import Path
import tokenize


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    problems = []
    count = 0
    for path in root.rglob('*.py'):
        if any(part in {'.venv', '.git', '__pycache__', 'build', 'dist'} or part.endswith('.egg-info') for part in path.parts):
            continue
        count += 1
        text = path.read_text(encoding='utf-8')
        for token in tokenize.generate_tokens(StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                first = next((letter for letter in token.string if letter.isalpha()), None)
                if first is not None and not first.islower():
                    problems.append(f'{path.relative_to(root)}:{token.start[0]}: комментарий начинается с большой буквы')
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(node):
                problems.append(f'{path.relative_to(root)}:{getattr(node, "lineno", 1)}: вместо docstring нужен комментарий через #')
    for problem in problems:
        print(problem)
    print(f'Проверено файлов: {count}; нарушений: {len(problems)}')
    return int(bool(problems))


if __name__ == '__main__':
    raise SystemExit(main())
