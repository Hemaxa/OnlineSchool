# извлечение токеновых триграмм и нормализованных поддеревьев без запуска кода

import ast
from collections import OrderedDict
import io
import keyword
import tokenize
from online_school.models import Submission
from online_school.similarity_models import CodeFeatures, IndexedSubmission, SourceSpan


# удалённые строки заменяются пустыми, чтобы сохранить исходную нумерацию
def strip_template(code: str, template: str) -> tuple[str, tuple[SourceSpan, ...]]:
    allowed = {line for line in template.splitlines() if line.strip()}
    matches = []
    filtered = []
    for number, line in enumerate(code.splitlines(), 1):
        if line.strip() and line in allowed:
            matches.append(SourceSpan(number, number, line))
            filtered.append('')
        else:
            filtered.append(line)
    return '\n'.join(filtered), tuple(matches)


def source_span(code: str, start: int, end: int) -> SourceSpan:
    return SourceSpan(start, end, '\n'.join(code.splitlines()[start - 1:end]))


def token_features(code: str, filtered: str, template: tuple[SourceSpan, ...]) -> CodeFeatures:
    ignored = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT,
               tokenize.DEDENT, tokenize.ENDMARKER, tokenize.ENCODING}
    tokens = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(filtered).readline):
            if token.type == tokenize.ERRORTOKEN and not token.string.isspace():
                return CodeFeatures({}, template, f'tokenize: недопустимый токен в строке {token.start[0]}')
            if token.type not in ignored and token.string.strip():
                tokens.append(token)
    except (tokenize.TokenError, IndentationError, SyntaxError) as error:
        return CodeFeatures({}, template, f'tokenize: {error}')
    features = {}
    for i in range(len(tokens) - 2):
        group = tokens[i:i + 3]
        key = repr(tuple((item.type, item.string) for item in group))
        # для каждого признака достаточно одного воспроизводимого основания
        if key not in features:
            features[key] = source_span(code, group[0].start[0], group[-1].end[0])
    return CodeFeatures(features, template)


# таблица имён строится по лексическому порядку, без анализа областей видимости
class NameNormalizer(ast.NodeTransformer):
    def __init__(self, names: dict[str, str]) -> None:
        self.names = names

    def generic_visit(self, node: ast.AST) -> ast.AST:
        for field in ('id', 'arg', 'name', 'attr', 'asname'):
            value = getattr(node, field, None)
            if isinstance(value, str) and value in self.names:
                setattr(node, field, self.names[value])
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            node.names = [self.names.get(name, name) for name in node.names]
        return super().generic_visit(node)


def ast_features(code: str, filtered: str, template: tuple[SourceSpan, ...]) -> CodeFeatures:
    try:
        tree = ast.parse(filtered)
    except (SyntaxError, ValueError) as error:
        line = getattr(error, 'lineno', None)
        return CodeFeatures({}, template, f'ast: {error.__class__.__name__}, строка {line}: {error}')
    names = {}
    for token in tokenize.generate_tokens(io.StringIO(filtered).readline):
        if token.type == tokenize.NAME and not keyword.iskeyword(token.string):
            if token.string not in names:
                names[token.string] = f'name_{len(names)}'
    tree = NameNormalizer(names).visit(tree)
    features = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.stmt):
            key = ast.dump(node, annotate_fields=True, include_attributes=False)
            if key not in features:
                features[key] = source_span(code, node.lineno, node.end_lineno or node.lineno)
    return CodeFeatures(features, template)


class FeatureBuilder:
    def __init__(self, cache_size: int = 128) -> None:
        if cache_size < 0:
            raise ValueError('Размер кэша не должен быть отрицательным.')
        self.cache_size = cache_size
        self._cache: OrderedDict[tuple[str, str, str], tuple[CodeFeatures, CodeFeatures]] = OrderedDict()
        self.hits = 0
        self.misses = 0

    def build(self, submission: Submission, template_code: str) -> IndexedSubmission:
        # ключ включает точный исходник ради неизменности цитат и версию алгоритма
        key = ('2.0.0', submission.code, template_code)
        if self.cache_size and key in self._cache:
            self.hits += 1
            self._cache.move_to_end(key)
            token, structural = self._cache[key]
            return IndexedSubmission(submission, token, structural)
        self.misses += 1
        filtered, template = strip_template(submission.code, template_code)
        token = token_features(submission.code, filtered, template)
        structural = ast_features(submission.code, filtered, template)
        if self.cache_size:
            self._cache[key] = (token, structural)
            if len(self._cache) > self.cache_size:
                self._cache.popitem(last=False)
        return IndexedSubmission(submission, token, structural)
