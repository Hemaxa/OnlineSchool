"""Простые анализаторы: принятый код рассматривается только как текст."""

from online_school.contracts import AnalysisContext
from online_school.models import AnalysisReport, Evidence, RubricFeedback, Submission


class LengthAnalyzer:
    def analyze(self, submission: Submission, context: AnalysisContext) -> AnalysisReport:
        text_count = sum(1 for line in submission.text.splitlines() if line.strip())
        code_count = sum(1 for line in submission.code.splitlines() if line.strip())
        return AnalysisReport(
            submission_id=submission.submission_id,
            analyzer_id="length",
            analyzer_version="1.0.0",
            rubric_feedback=(
                RubricFeedback("text_length", f"Непустых строк текста: {text_count}."),
                RubricFeedback("code_length", f"Непустых строк кода: {code_count}."),
            ),
        )


class TemplateAnalyzer:
    def analyze(self, submission: Submission, context: AnalysisContext) -> AnalysisReport:
        evidence = []
        total_lines = 0
        fields = (
            ("text", submission.text, context.assignment.template_text),
            ("code", submission.code, context.assignment.template_code),
        )
        for source, content, template in fields:
            allowed_lines = {line for line in template.splitlines() if line.strip()}
            # Сначала нумеруем исходные строки, а потом пропускаем пустые.
            # Так evidence сохраняет настоящие номера, начиная с 1.
            for number, line in enumerate(content.splitlines(), start=1):
                if not line.strip():
                    continue
                total_lines += 1
                if line in allowed_lines:
                    evidence.append(Evidence(source, number, number, line))
        similarity = len(evidence) / total_lines if total_lines else 0.0
        return AnalysisReport(
            submission_id=submission.submission_id,
            analyzer_id="template",
            analyzer_version="1.0.0",
            rubric_feedback=(RubricFeedback(
                "allowed_template",
                f"Точных совпадений с шаблоном: {len(evidence)} из {total_lines} непустых строк. "
                "Совпадение с этим шаблоном разрешено и само по себе не является нарушением.",
            ),),
            similarity=similarity,
            evidence=tuple(evidence),
        )
