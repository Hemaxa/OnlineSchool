# синхронные анализаторы получают снимок данных без соединения с базой

import asyncio
from concurrent.futures import Executor, ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import asdict
from hashlib import sha256
import json

from online_school.analyzers import LengthAnalyzer, TemplateAnalyzer
from online_school.contracts import AnalysisContext
from online_school.features import FeatureBuilder
from online_school.models import AnalysisReport, Assignment, Evidence, RubricFeedback, Submission
from online_school.repositories import InMemorySubmissionRepository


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


ANALYZERS = {"length": LengthAnalyzer, "template": TemplateAnalyzer, "features": FeatureAnalyzer}


def analyze_sync(submission: Submission, assignment: Assignment, analyzer_id: str) -> AnalysisReport:
    submissions = InMemorySubmissionRepository()
    submissions.add(submission)
    context = AnalysisContext(assignment, submissions)
    return ANALYZERS[analyzer_id]().analyze(submission, context)


class SyncAdapter:
    def __init__(self, analyzer_id: str) -> None:
        self.analyzer_id = analyzer_id
        self.version = "2.0.0" if analyzer_id == "features" else "1.0.0"

    def config_hash(self, assignment: Assignment) -> str:
        config = {"assignment": asdict(assignment), "version": self.version}
        raw = json.dumps(config, ensure_ascii=False, sort_keys=True)
        return sha256(raw.encode("utf-8")).hexdigest()

    def executor(self, limit: int) -> Executor:
        if self.analyzer_id == "features":
            return ProcessPoolExecutor(max_workers=limit)
        return ThreadPoolExecutor(max_workers=limit)

    async def analyze(self, submission: Submission, assignment: Assignment, pool: Executor) -> AnalysisReport:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(pool, analyze_sync, submission, assignment, self.analyzer_id)


class SlowAdapter(SyncAdapter):
    # событие позволяет остановить адаптер в известной точке без подбора задержек
    def __init__(self, delay: float = 0, *, gate: asyncio.Event | None = None, fail: bool = False) -> None:
        super().__init__("slow")
        self.delay = delay
        self.gate = gate
        self.fail = fail
        self.started = asyncio.Event()
        self.active = 0
        self.peak = 0

    async def analyze(self, submission: Submission, assignment: Assignment, pool: Executor) -> AnalysisReport:
        self.active += 1
        self.peak = max(self.peak, self.active)
        self.started.set()
        try:
            if self.gate is not None:
                await self.gate.wait()
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.fail:
                raise RuntimeError("Тестовая ошибка адаптера.")
            feedback = RubricFeedback("slow", "Ожидание завершено.")
            return AnalysisReport(submission.submission_id, self.analyzer_id, self.version, (feedback,))
        finally:
            self.active -= 1
