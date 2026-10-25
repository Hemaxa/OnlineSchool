"""Здесь собираются зависимости. Реестр создаётся заново для приложения."""

from online_school.analyzers import LengthAnalyzer, TemplateAnalyzer
from online_school.contracts import AnalyzerFactory


def create_analyzer_registry() -> dict[str, AnalyzerFactory]:
    return {"length": LengthAnalyzer, "template": TemplateAnalyzer}
