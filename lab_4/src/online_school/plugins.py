# плагин получает копию контекста без подключения к журналу

import ast
from collections.abc import Callable
from dataclasses import dataclass, replace
from math import isfinite

from online_school.analyzers import LengthAnalyzer, TemplateAnalyzer
from online_school.contracts import AnalysisContext, Analyzer
from online_school.declaration import DeclarationAnalyzer
from online_school.features import FeatureBuilder
from online_school.models import AnalysisReport, Assignment, Evidence, RubricFeedback, Submission
from online_school.policy import PermanentError, TransientError
from online_school.repositories import InMemorySubmissionRepository


@dataclass(frozen=True)
class Plugin:
    version: str
    factory: Callable[[], Analyzer]
    cpu: bool = False


class FeatureAnalyzer:
    def analyze(self, submission: Submission, context: AnalysisContext) -> AnalysisReport:
        indexed = FeatureBuilder(cache_size=0).build(submission, context.assignment.template_code)
        feedback = tuple(
            RubricFeedback(method, features.error or f"Уникальных признаков: {len(features.values)}.")
            for method, features in (("token", indexed.token), ("ast", indexed.ast))
        )
        evidence = tuple(
            Evidence("code", span.start_line, span.end_line, span.quote)
            for span in indexed.ast.template
        )
        return AnalysisReport(submission.submission_id, "features", "2.0.0", feedback, evidence=evidence)


class UnstableAnalyzer:
    # сбои привязаны к вымышленным идентификаторам из демонстрационного файла
    def analyze(self, submission: Submission, context: AnalysisContext) -> AnalysisReport:
        if submission.submission_id == "demo-offline":
            raise TransientError()
        if submission.submission_id == "demo-retry" and context.attempt_no == 1:
            raise TransientError()
        if submission.submission_id == "demo-broken":
            raise RuntimeError("Внутренний сбой плагина.")
        report = TemplateAnalyzer().analyze(submission, context)
        return replace(report, analyzer_id="unstable")


def registry() -> dict[str, Plugin]:
    return {
        "length": Plugin("1.0.0", LengthAnalyzer),
        "template": Plugin("1.0.0", TemplateAnalyzer),
        "features": Plugin("2.0.0", FeatureAnalyzer, cpu=True),
        "declaration": Plugin("1.0.0", DeclarationAnalyzer),
        "unstable": Plugin("1.0.0", UnstableAnalyzer),
    }


def validate_report(report: AnalysisReport, submission: Submission, name: str, version: str) -> None:
    if not isinstance(report, AnalysisReport):
        raise PermanentError()
    if (report.submission_id, report.analyzer_id, report.analyzer_version) != (
        submission.submission_id, name, version
    ):
        raise PermanentError()
    if not report.rubric_feedback:
        raise PermanentError()
    for item in report.rubric_feedback:
        if not isinstance(item, RubricFeedback) or not item.criterion.strip() or not item.message.strip():
            raise PermanentError()
    for value in (report.similarity, *(item.score for item in report.rubric_feedback)):
        if value is not None and (type(value) not in (float, int) or not isfinite(value) or not 0 <= value <= 1):
            raise PermanentError()
    for fragment in report.evidence:
        if not isinstance(fragment, Evidence) or fragment.source not in ("text", "code"):
            raise PermanentError()
        lines = getattr(submission, fragment.source).splitlines()
        if not 1 <= fragment.start_line <= fragment.end_line <= len(lines):
            raise PermanentError()
        if fragment.quote != "\n".join(lines[fragment.start_line - 1:fragment.end_line]):
            raise PermanentError()


def analyze(plugin: Plugin, name: str, submission: Submission, assignment: Assignment,
            attempt_no: int) -> AnalysisReport:
    # до обращения к зависимости проверяем синтаксис без исполнения сдачи
    try:
        ast.parse(submission.code)
    except (SyntaxError, ValueError, RecursionError) as error:
        raise PermanentError("invalid_code") from error
    submissions = InMemorySubmissionRepository()
    submissions.add(submission)
    context = AnalysisContext(assignment, submissions, attempt_no)
    report = plugin.factory().analyze(submission, context)
    validate_report(report, submission, name, plugin.version)
    return report
