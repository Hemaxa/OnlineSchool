import unittest
from dataclasses import replace

from online_school.errors import SchemaError
from online_school.parsing import validate_submission
from online_school.plugins import analyze, registry, validate_report
from online_school.policy import PermanentError, RetryPolicy, TransientError
from tests.helpers import assignment, submission_data


class PolicyTests(unittest.TestCase):
    def test_controlled_exponential_backoff(self) -> None:
        policy = RetryPolicy(backoff=2, jitter=0.5)
        self.assertEqual([policy.delay(i, lambda: 0.5) for i in (1, 2, 3)], [2.25, 4.25, 8.25])

    def test_invalid_configuration(self) -> None:
        for case in ({"max_attempts": 0}, {"max_attempts": True}, {"timeout": 0},
                     {"backoff": -1}, {"jitter": float("nan")}, {"timeout": float("inf")}):
            with self.subTest(case=case), self.assertRaises(SchemaError):
                RetryPolicy(**case)

    def test_plugin_contract_and_evidence(self) -> None:
        submission = validate_submission(submission_data())
        for name, plugin in registry().items():
            with self.subTest(plugin=name):
                report = analyze(plugin, name, submission, assignment(), 1)
                self.assertEqual(report.analyzer_id, name)
                self.assertEqual(report.analyzer_version, plugin.version)
                self.assertTrue(report.rubric_feedback)
                invalid = replace(report, submission_id="other")
                with self.assertRaises(PermanentError):
                    validate_report(invalid, submission, name, plugin.version)
                if report.evidence:
                    wrong = replace(report.evidence[0], quote="выдуманная цитата")
                    with self.assertRaises(PermanentError):
                        validate_report(replace(report, evidence=(wrong,)), submission, name, plugin.version)

    def test_bad_code_precedes_temporary_failure(self) -> None:
        submission = replace(validate_submission(submission_data()), submission_id="demo-offline")
        plugin = registry()["unstable"]
        with self.assertRaises(TransientError):
            analyze(plugin, "unstable", submission, assignment(), 1)
        with self.assertRaises(PermanentError):
            analyze(plugin, "unstable", replace(submission, code="if :"), assignment(), 1)
