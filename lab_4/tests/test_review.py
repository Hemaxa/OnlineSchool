import json
from contextlib import closing
import sqlite3

from online_school.journal import Journal, SCHEMA
from tests.cli_case import CliCase


class ReviewTests(CliCase):
    def setUp(self) -> None:
        super().setUp()
        self.cli("submit", "data/submissions.jsonl")
        self.cli("analyze", "sub-003", "--key", "work")
        self.teacher = ("decide", "--key", "work", "--teacher-id", "teacher-1")
        self.student = ("student", "--key", "work", "--student-id", "student-002")

    def test_analysis_cannot_issue_decisions(self) -> None:
        report = self.cli("report", "--key", "work")
        self.assertTrue(report["ai_declaration"]["used"])
        self.assertNotIn("outcome", report)
        self.assertEqual(self.cli("history", "--key", "work")["decisions"], [])
        self.assertIsNone(self.cli(*self.student)["decision"])

    def test_violation_requires_rationale_even_with_matching_lines(self) -> None:
        outcome = ("--outcome", "policy_violation")
        self.assertEqual(self.cli(*self.teacher, *outcome, "--rationale", "  ", expected=1)["field"], "rationale")
        self.assertEqual(self.cli("history", "--key", "work")["decisions"], [])
        saved = self.cli(*self.teacher, *outcome, "--rationale", "Проверено преподавателем.")
        self.assertEqual(saved["outcome"], "policy_violation")

    def test_decision_history_and_public_feedback(self) -> None:
        before = self.cli("report", "--key", "work")
        first = self.cli(*self.teacher, "--outcome", "needs_clarification", "--rationale", "PRIVATE-1",
                         "--feedback", "Поясните формулу.")
        second = self.cli(*self.teacher, "--outcome", "no_issue", "--rationale", "PRIVATE-2",
                          "--feedback", "Пояснение принято.")
        self.assertNotEqual(first["decision_id"], second["decision_id"])
        self.assertEqual(first["report_id"], before["report_id"])
        self.assertEqual(self.cli("history", "--key", "work")["decisions"], [first, second])
        self.assertEqual(self.cli("report", "--key", "work"), before)
        visible = self.cli(*self.student)
        self.assertEqual(visible["decision"]["outcome"], "no_issue")
        self.assertEqual(visible["decision"]["feedback"], "Пояснение принято.")
        for secret in ("PRIVATE", "rationale", "teacher-1", "teacher_id"):
            self.assertNotIn(secret, json.dumps(visible))
        self.assertEqual(self.cli("student", "--key", "work", "--student-id", "student-001",
                                  expected=1)["code"], "not_found")

    def test_declaration_plugin_via_cli(self) -> None:
        self.cli("analyze", "sub-003", "--analyzer", "declaration", "--key", "check")
        report = self.cli("report", "--key", "check")
        self.assertEqual(report["rubric_feedback"][0]["criterion"], "ai_declaration")
        self.assertEqual(self.cli("history", "--key", "check")["decisions"], [])

    def test_extended_template_changes_only_new_report(self) -> None:
        original = self.cli("report", "--key", "work")
        self.cli("analyze", "sub-003", "--key", "extended", "--assignments", "data/assignments_extended.json")
        updated = self.cli("report", "--key", "extended")
        self.assertNotEqual(original["config_hash"], updated["config_hash"])
        self.assertEqual((original["similarity"], updated["similarity"]), (0.4, 0.6))
        self.assertEqual(self.cli("report", "--key", "work"), original)

    def test_stage_a_journal_upgrade_keeps_submissions(self) -> None:
        path = self.path.with_name("stage-a.sqlite3")
        with closing(sqlite3.connect(path)) as db:
            db.executescript(SCHEMA)
            with closing(Journal(self.path)) as existing:
                row = existing.db.execute("SELECT * FROM submissions LIMIT 1").fetchone()
            with db:
                db.execute("INSERT INTO submissions VALUES (?,?)", tuple(row))
        with closing(Journal(path)) as upgraded:
            self.assertEqual(upgraded.db.execute("PRAGMA user_version").fetchone()[0], 5)
            self.assertEqual(len(upgraded), 1)
            self.assertEqual(upgraded.db.execute("SELECT COUNT(*) FROM decisions").fetchone()[0], 0)
