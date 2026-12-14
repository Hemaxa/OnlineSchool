# пример подключения дополнительного критерия без изменения исполнителя

from online_school.contracts import AnalysisContext
from online_school.models import AnalysisReport, RubricFeedback, Submission


class DeclarationAnalyzer:
    def analyze(self, submission: Submission, context: AnalysisContext) -> AnalysisReport:
        declaration = submission.ai_declaration
        if not declaration.used:
            message = "В декларации использование ИИ не указано."
        elif declaration.description.strip():
            message = "Описание помощи заполнено."
        else:
            message = "Нужно уточнить характер помощи."
        feedback = RubricFeedback("ai_declaration", message)
        return AnalysisReport(submission.submission_id, "declaration", "1.0.0", (feedback,))
