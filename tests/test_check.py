import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from clearship.cli import main
from clearship.policy import Evidence, Policy, evaluate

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

    def test_v2_flaky_critical_and_failing_minority_slice_block(self):
        policy = Policy.parse({
            "schema_version": 2, "dataset": "v2", "min_cases": 4,
            "min_pass_percent": 70, "critical_cases": ["c0"], "min_trials": 2,
            "severity": {"critical": {"weight": 5, "min_pass_percent": 100}, "normal": {"weight": 1}},
            "slices": {"minority": {"min_cases": 2, "min_pass_percent": 100}},
        })
        evidence = Evidence.parse({
            "schema_version": 2, "candidate": "rev", "dataset": "v2", "evaluator": "eval",
            "cases": [
                {"id": "c0", "trials": [True, False], "severity": "critical", "slices": ["minority"], "metadata": {"note": "ignored by rules"}},
                {"id": "c1", "trials": [True, True], "severity": "normal", "slices": ["minority"]},
                {"id": "c2", "trials": [True, True], "severity": "normal"},
                {"id": "c3", "trials": [True, True], "severity": "normal"},
            ],
        })
        report = evaluate(policy, evidence, "rev")
        self.assertEqual(report["decision"], "block")
        self.assertIn("c0", report["flaky_case_ids"])
        rules = {rule["id"]: rule for rule in report["rules"]}
        self.assertFalse(rules["critical_flaky"]["passed"])
        self.assertFalse(rules["slice:minority"]["passed"])
        self.assertEqual(report["metadata"]["c0"]["note"], "ignored by rules")

    def test_v2_locked_case_set_catches_dropped_case(self):
        policy_value = {"schema_version": 2, "dataset": "v2", "min_cases": 1,
                        "min_pass_percent": 0, "critical_cases": [], "case_ids": ["a", "b"]}
        policy = Policy.parse(policy_value)
        evidence = Evidence.parse({"schema_version": 2, "candidate": "rev", "dataset": "v2", "evaluator": "eval",
                                   "cases": [{"id": "a", "trials": [True]}]})
        report = evaluate(policy, evidence, "rev")
        self.assertEqual(report["decision"], "block")
        lock = next(rule for rule in report["rules"] if rule["id"] == "locked_case_manifest")
        self.assertEqual(lock["missing_case_ids"], ["b"])

    def test_v1_policy_accepts_v2_evidence_using_all_trial_outcome(self):
        policy = Policy.parse({"schema_version": 1, "dataset": "v1", "min_cases": 1,
                               "min_pass_percent": 100, "critical_cases": ["critical"]})
        evidence = Evidence.parse({"schema_version": 2, "candidate": "rev", "dataset": "v1", "evaluator": "eval",
                                   "cases": [{"id": "critical", "trials": [True, False]}]})
        report = evaluate(policy, evidence, "rev")
        self.assertEqual(report["decision"], "block")
        self.assertEqual([rule["id"] for rule in report["rules"]], [
            "minimum_cases", "minimum_pass_percent", "critical_coverage", "critical_failures",
        ])

    def test_inconsistent_evidence_manifest_digest_is_an_input_error_without_policy_lock(self):
        policy = Policy.parse({"schema_version": 2, "dataset": "v2", "min_cases": 1,
                               "min_pass_percent": 0, "critical_cases": []})
        with self.assertRaisesRegex(ValueError, "evidence case manifest digest"):
            evaluate(policy, Evidence.parse({
                "schema_version": 2, "candidate": "rev", "dataset": "v2", "evaluator": "eval",
                "case_manifest_sha256": "0" * 64, "cases": [{"id": "a", "trials": [True]}],
            }), "rev")

    def test_v2_cli_subprocess_writes_markdown(self):
        policy = self.directory / "v2.toml"
        policy.write_text('schema_version = 2\ndataset = "v2"\nmin_cases = 1\nmin_pass_percent = 100\ncritical_cases = []\nmin_trials = 2\n')
        evidence = self.directory / "v2.json"
        evidence.write_text(json.dumps({"schema_version": 2, "candidate": "rev", "dataset": "v2", "evaluator": "eval",
                                        "cases": [{"id": "case-a", "trials": [True, False], "metadata": {"note": "inert"}}]}))
        report, markdown = self.directory / "out.json", self.directory / "out.md"
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
        result = subprocess.run([sys.executable, "-m", "clearship", "check", "--policy", str(policy),
                                 "--evidence", str(evidence), "--candidate", "rev", "--report", str(report),
                                 "--markdown", str(markdown)], capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("requires 2 trials", markdown.read_text())
        evidence.write_text('{"schema_version":2,"candidate":"rev","dataset":"v2","evaluator":"eval","cases":[{"id":"case-a","trials":[true,true],"metadata":{"score":1e999}}]}')
        result = subprocess.run([sys.executable, "-m", "clearship", "check", "--policy", str(policy),
                                 "--evidence", str(evidence), "--candidate", "rev", "--report", str(report)],
                                capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, 2)
        self.assertIn("JSON numbers must be finite", json.loads(report.read_text())["error"])

    def test_failing_minority_slice_blocks_while_aggregate_passes(self):
        policy = Policy.parse({
            "schema_version": 2, "dataset": "v2", "min_cases": 3,
            "min_pass_percent": 60, "critical_cases": [],
            "slices": {"minority": {"min_cases": 1, "min_pass_percent": 100}},
        })
        evidence = Evidence.parse({
            "schema_version": 2, "candidate": "rev", "dataset": "v2", "evaluator": "eval",
            "cases": [
                {"id": "a", "trials": [False], "slices": ["minority"]},
                {"id": "b", "trials": [True]}, {"id": "c", "trials": [True]},
            ],
        })
        report = evaluate(policy, evidence, "rev")
        rules = {rule["id"]: rule for rule in report["rules"]}
        self.assertTrue(rules["weighted_pass_percent"]["passed"])
        self.assertFalse(rules["slice:minority"]["passed"])

    def test_policy_weight_changes_aggregate_decision(self):
        evidence = Evidence.parse({
            "schema_version": 2, "candidate": "rev", "dataset": "v2", "evaluator": "eval",
            "cases": [
                {"id": "expensive", "trials": [False], "severity": "high"},
                {"id": "ordinary", "trials": [True], "severity": "low"},
            ],
        })
        def with_weight(weight):
            return Policy.parse({
                "schema_version": 2, "dataset": "v2", "min_cases": 1,
                "min_pass_percent": 40, "critical_cases": [],
                "severity": {"high": {"weight": weight}, "low": {"weight": 1}},
            })
        self.assertEqual(evaluate(with_weight(1), evidence, "rev")["decision"], "pass")
        self.assertEqual(evaluate(with_weight(3), evidence, "rev")["decision"], "block")

    def test_baseline_diff_is_advisory_and_reports_both_transitions(self):
        policy = self.directory / "policy.toml"
        policy.write_text('schema_version = 2\ndataset = "v2"\nmin_cases = 2\nmin_pass_percent = 0\ncritical_cases = []\n')
        evidence = self.directory / "evidence.json"
        evidence.write_text(json.dumps({"schema_version": 2, "candidate": "new", "dataset": "v2", "evaluator": "eval",
                                        "cases": [{"id": "a", "trials": [True]}, {"id": "b", "trials": [False]}]}))
        baseline_path = self.directory / "baseline.json"
        baseline_path.write_text(json.dumps({"schema_version": 2, "decision": "pass", "dataset": "v2",
                                             "candidate": "old", "failed_case_ids": [], "case_ids": ["a", "b"]}))
        report_path = self.directory / "baseline-report.json"
        markdown = self.directory / "baseline-report.md"
        args = ["check", "--policy", str(policy), "--evidence", str(evidence), "--candidate", "new",
                "--report", str(report_path), "--markdown", str(markdown)]
        self.assertEqual(main(args), 0)
        baseline_path.write_text(report_path.read_text())
        evidence.write_text(json.dumps({"schema_version": 2, "candidate": "new", "dataset": "v2", "evaluator": "eval",
                                        "cases": [{"id": "a", "trials": [False]}, {"id": "b", "trials": [True]}]}))
        self.assertEqual(main(args + ["--baseline", str(baseline_path)]), 0)
        report = json.loads(report_path.read_text())
        self.assertEqual(report["baseline_diff"]["newly_failing_case_ids"], ["a"])
        self.assertEqual(report["baseline_diff"]["newly_passing_case_ids"], ["b"])
        self.assertEqual(report["decision"], "pass")

    def test_report_schema_version_follows_inputs(self):
        _, v1_report, _ = self.check(EXAMPLE / "passing.json", "mock-passing")
        self.assertEqual(v1_report["schema_version"], 1)
        self.assertNotIn("evidence_schema_version", v1_report)
        policy = Policy.parse({"schema_version": 1, "dataset": "d", "min_cases": 1,
                               "min_pass_percent": 0, "critical_cases": []})
        evidence = Evidence.parse({"schema_version": 2, "candidate": "rev", "dataset": "d", "evaluator": "e",
                                   "cases": [{"id": "a", "trials": [True]}]})
        self.assertEqual(evaluate(policy, evidence, "rev")["schema_version"], 2)

    def test_non_integer_schema_versions_are_input_errors(self):
        base = {"candidate": "rev", "dataset": "d", "evaluator": "e", "cases": [{"id": "a", "trials": [True]}]}
        for version in (2.0, "2", True, 1.0):
            with self.subTest(version=version):
                with self.assertRaisesRegex(ValueError, "schema_version"):
                    Evidence.parse({"schema_version": version, **base})
                with self.assertRaisesRegex(ValueError, "schema_version"):
                    Policy.parse({"schema_version": version, "dataset": "d", "min_cases": 1,
                                  "min_pass_percent": 0, "critical_cases": []})

    def test_float_schema_version_in_evidence_file_exits_2(self):
        evidence = json.loads((EXAMPLE / "passing.json").read_text())
        evidence["schema_version"] = 2.0
        evidence["cases"] = [{"id": case["id"], "trials": [case["passed"]]} for case in evidence["cases"]]
        path = self.directory / "evidence.json"
        path.write_text(json.dumps(evidence))
        status, report, _ = self.check(path, "mock-passing")
        self.assertEqual((status, report["decision"]), (2, "error"))

    def test_v1_malformed_evidence_keeps_v1_error_messages(self):
        path = self.directory / "evidence.json"
        for content in ('{"schema_version": 1}', "[]"):
            with self.subTest(content=content):
                path.write_text(content)
                status, report, _ = self.check(path, "mock-passing")
                self.assertEqual(status, 2)
                self.assertEqual(report["error"], "evidence must contain exactly: candidate, cases, dataset, evaluator, schema_version")

    def test_deeply_nested_json_is_an_input_error(self):
        path = self.directory / "deep.json"
        path.write_text('{"schema_version": 2, "cases": [' + "[" * 100000 + "]" * 100000 + "]}")
        status, report, _ = self.check(path, "mock-passing")
        self.assertEqual((status, report["decision"]), (2, "error"))
        self.assertIn("nested too deeply", report["error"])

    def test_v2_policy_requires_v2_evidence(self):
        policy = Policy.parse({"schema_version": 2, "dataset": "merchant-onboarding-v1", "min_cases": 1,
                               "min_pass_percent": 0, "critical_cases": []})
        evidence = Evidence.parse(json.loads((EXAMPLE / "passing.json").read_text()))
        with self.assertRaisesRegex(ValueError, "schema v2 policy requires schema v2 evidence"):
            evaluate(policy, evidence, "mock-passing")

    def test_severity_tier_threshold_blocks_and_empty_tier_is_skipped(self):
        policy = Policy.parse({
            "schema_version": 2, "dataset": "d", "min_cases": 2, "min_pass_percent": 0, "critical_cases": [],
            "severity": {"high": {"weight": 3, "min_pass_percent": 100}, "low": {"weight": 1},
                         "unused": {"weight": 1, "min_pass_percent": 100}},
        })
        evidence = Evidence.parse({"schema_version": 2, "candidate": "rev", "dataset": "d", "evaluator": "e", "cases": [
            {"id": "a", "trials": [True], "severity": "high"},
            {"id": "b", "trials": [False], "severity": "high"},
            {"id": "c", "trials": [True], "severity": "low"},
        ]})
        report = evaluate(policy, evidence, "rev")
        rules = {rule["id"]: rule for rule in report["rules"]}
        self.assertEqual(report["decision"], "block")
        self.assertFalse(rules["severity:high"]["passed"])
        self.assertEqual(rules["severity:high"]["case_ids"], ["b"])
        self.assertNotIn("severity:unused", rules)
        self.assertEqual(rules["weighted_pass_percent"]["actual"], round(400 / 7, 4))

    def test_unconfigured_severity_is_an_input_error(self):
        policy = Policy.parse({"schema_version": 2, "dataset": "d", "min_cases": 1, "min_pass_percent": 0,
                               "critical_cases": [], "severity": {"high": {"weight": 2}}})
        evidence = Evidence.parse({"schema_version": 2, "candidate": "rev", "dataset": "d", "evaluator": "e",
                                   "cases": [{"id": "a", "trials": [True], "severity": "other"}]})
        with self.assertRaisesRegex(ValueError, "unconfigured severity"):
            evaluate(policy, evidence, "rev")

    def test_critical_case_outside_locked_case_set_is_an_input_error(self):
        with self.assertRaisesRegex(ValueError, "not in policy.case_ids: c"):
            Policy.parse({"schema_version": 2, "dataset": "d", "min_cases": 1, "min_pass_percent": 0,
                          "critical_cases": ["c"], "case_ids": ["a", "b"]})

    def test_baseline_with_v1_evidence_is_a_clear_input_error(self):
        baseline = self.directory / "baseline.json"
        baseline.write_text("{}")
        status, report, _ = self.check(EXAMPLE / "passing.json", "mock-passing", "--baseline", str(baseline))
        self.assertEqual((status, report["error"]), (2, "--baseline requires schema v2 evidence"))
