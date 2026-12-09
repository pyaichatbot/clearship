import json
import tempfile
import unittest
from pathlib import Path

from clearship.cli import main

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "merchant-onboarding"


class CheckTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.directory = Path(work.name)

    def check(self, evidence, candidate, *options):
        report = self.directory / "report.json"
        markdown = self.directory / "report.md"
        status = main(
            [
                "check", "--policy", str(EXAMPLE / "agent-release.toml"),
                "--evidence", str(evidence), "--candidate", candidate,
                "--report", str(report), "--markdown", str(markdown),
                *options,
            ]
        )
        summary = markdown.read_text()
        return status, json.loads(report.read_text()), summary

    def test_policy_block_even_when_overall_threshold_passes(self):
        status, report, summary = self.check(EXAMPLE / "blocked.json", "mock-blocked")
        self.assertEqual(status, 1)
        self.assertEqual(report["decision"], "block")
        self.assertEqual(report["passed_cases"], 49)
        self.assertTrue(report["rules"][1]["passed"])
        self.assertIn("missing-identity-document", summary)

    def test_pass_and_replay_are_deterministic(self):
        args = (EXAMPLE / "passing.json", "mock-passing")
        first = self.check(*args)
        self.assertEqual(first[0], 0)
        self.assertEqual(first[1]["decision"], "pass")
        self.assertEqual(first, self.check(*args))

    def test_report_only_preserves_policy_decision(self):
        status, report, _ = self.check(EXAMPLE / "blocked.json", "mock-blocked", "--report-only")
        self.assertEqual((status, report["decision"]), (0, "block"))

    def test_stale_or_missing_evidence_errors_in_report_only_mode(self):
        for path in (EXAMPLE / "passing.json", self.directory / "absent.json"):
            with self.subTest(path=path):
                status, report, _ = self.check(path, "new-revision", "--report-only")
                self.assertEqual((status, report["decision"]), (2, "error"))

    def test_omitting_critical_case_blocks_despite_sufficient_coverage(self):
        evidence = json.loads((EXAMPLE / "passing.json").read_text())
        evidence["cases"][0]["id"] = "different-case"
        path = self.directory / "evidence.json"
        path.write_text(json.dumps(evidence))
        status, report, _ = self.check(path, "mock-passing")
        self.assertEqual(status, 1)
        self.assertEqual(report["rules"][2]["case_ids"], ["missing-identity-document"])

    def test_duplicate_case_is_an_input_error(self):
        evidence = json.loads((EXAMPLE / "passing.json").read_text())
        evidence["cases"].append(evidence["cases"][0])
        path = self.directory / "evidence.json"
        path.write_text(json.dumps(evidence))
        status, report, _ = self.check(path, "mock-passing")
        self.assertEqual((status, report["decision"]), (2, "error"))
