import io
import json
import tempfile
import unittest
import zipfile
import urllib.request
from pathlib import Path
from unittest.mock import patch

from clearship.github_action import MARKER, PublishError, _SafeRedirect, publish

SHA = "a" * 40
REPOSITORY = "owner/repo"


def make_report(decision="pass", candidate=SHA):
    return {
        "schema_version": 1,
        "decision": decision,
        "candidate": candidate,
        "dataset": "demo-v1",
        "evaluator": "eval-v1",
        "total_cases": 1,
        "passed_cases": 1 if decision == "pass" else 0,
        "rules": [
            {"id": "minimum_cases", "passed": True, "actual": 1, "required": 1},
            {"id": "minimum_pass_percent", "passed": decision == "pass", "actual": 100 if decision == "pass" else 0, "required": 95},
            {"id": "critical_coverage", "passed": True, "case_ids": []},
            {"id": "critical_failures", "passed": decision == "pass", "case_ids": [] if decision == "pass" else ["critical-case"]},
        ],
        "failed_case_ids": [] if decision == "pass" else ["critical-case"],
        "policy_sha256": "1" * 64,
        "evidence_sha256": "2" * 64,
    }


def make_v2_report(decision="pass", candidate=SHA):
    report = make_report(decision, candidate)
    report["total_cases"] = 2
    report["passed_cases"] = 2 if decision == "pass" else 1
    report["failed_case_ids"] = [] if decision == "pass" else ["critical-case"]
    report["rules"] = [
        {"id": "minimum_cases", "passed": True, "actual": 2, "required": 2},
        {"id": "weighted_pass_percent", "passed": decision == "pass", "actual": 100 if decision == "pass" else 50, "required": 95},
        {"id": "critical_coverage", "passed": True, "case_ids": []},
        {"id": "critical_failures", "passed": decision == "pass", "case_ids": [] if decision == "pass" else ["critical-case"]},
        {"id": "critical_flaky", "passed": True, "case_ids": []},
        {"id": "minimum_trials", "passed": True, "case_ids": [], "required": 2},
        {"id": "severity:high", "passed": True, "actual": 100, "required": 95, "case_ids": []},
        {"id": "slice:checkout", "passed": True, "actual": 100, "required": 90, "total_cases": 2, "min_cases": 2, "failed_case_ids": []},
        {"id": "locked_case_manifest", "passed": True, "expected_sha256": "3" * 64, "actual_sha256": "3" * 64, "missing_case_ids": [], "unexpected_case_ids": []},
    ]
    report.update({
        "schema_version": 2,
        "evidence_schema_version": 2,
        "flaky_case_ids": [],
        "metadata": {"case-1": {"markdown": "<!-- arbitrary untrusted metadata -->"}},
        "case_manifest_sha256": "3" * 64,
        "case_ids": ["case-1", "case-2"],
    })
    return report


def archive(report=None, extra=None):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as zipped:
        zipped.writestr("clearship-report.json", json.dumps(report or make_report()))
        if extra:
            zipped.writestr("unexpected.txt", "untrusted")
    return stream.getvalue()


class FakeGitHub:
    archive = archive()
    comments = []
    head_sha = SHA
    calls = []

    def __init__(self, token, repository, api_url=None):
        self.calls = []
        type(self).calls = self.calls

    def artifact_bytes(self, run_id, artifact_name):
        self.calls.append(("ARTIFACT", run_id, artifact_name))
        return type(self).archive

    def request(self, method, path, payload=None):
        self.calls.append((method, path, payload))
        if "/pulls/" in path:
            return 200, {"state": "open", "head": {"sha": type(self).head_sha}}
        if "/comments?" in path:
            return 200, type(self).comments
        return 201, {"id": 101}


class PublisherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.event_path = Path(self.temp.name) / "event.json"
        self.write_event()
        FakeGitHub.archive = archive()
        FakeGitHub.comments = []
        FakeGitHub.head_sha = SHA
        FakeGitHub.calls = []

    def write_event(self, *, sha=SHA, conclusion="success", name="Clearship Gate", event="pull_request", association_sha=SHA):
        payload = {"workflow_run": {
            "id": 77,
            "name": name,
            "event": event,
            "status": "completed",
            "conclusion": conclusion,
            "head_sha": sha,
            "repository": {"full_name": REPOSITORY},
            "pull_requests": [{"number": 5, "head": {"sha": association_sha}}],
        }}
        self.event_path.write_text(json.dumps(payload))

    def run_publish(self):
        with patch("clearship.github_action.GitHub", FakeGitHub):
            publish("token", REPOSITORY, str(self.event_path), "decision-1", "Clearship Gate")

    def test_pass_posts_sanitized_markdown_without_user_lookup(self):
        FakeGitHub.archive = archive(extra=True)
        # Unexpected files fail closed before publishing.
        with self.assertRaises(PublishError):
            self.run_publish()
        FakeGitHub.archive = archive()
        self.run_publish()
        mutations = [call for call in FakeGitHub.calls if call[0] in ("POST", "PATCH")]
        self.assertEqual(len(mutations), 1)
        self.assertEqual(mutations[0][0], "POST")
        self.assertTrue(mutations[0][2]["body"].startswith(MARKER))
        self.assertFalse(any("/user" in str(call) for call in FakeGitHub.calls))

    def test_block_updates_only_bot_marked_comment(self):
        FakeGitHub.archive = archive(make_report("block"))
        self.write_event(conclusion="failure")
        FakeGitHub.comments = [{"id": 22, "user": {"login": "github-actions[bot]", "type": "Bot"}, "body": MARKER + "\nold"}]
        self.run_publish()
        mutations = [call for call in FakeGitHub.calls if call[0] in ("POST", "PATCH")]
        self.assertEqual(mutations[0][0], "PATCH")
        self.assertEqual(mutations[0][1], f"/repos/{REPOSITORY}/issues/comments/22")

    def test_mismatched_association_fails_before_api(self):
        self.write_event(association_sha="b" * 40)
        with patch("clearship.github_action.GitHub", FakeGitHub):
            with self.assertRaises(PublishError):
                publish("token", REPOSITORY, str(self.event_path))
        self.assertEqual(FakeGitHub.calls, [])

    def test_stale_or_closed_pull_request_does_not_publish(self):
        FakeGitHub.head_sha = "b" * 40
        with patch("clearship.github_action.GitHub", FakeGitHub):
            with self.assertRaises(PublishError):
                publish("token", REPOSITORY, str(self.event_path))
        self.assertFalse(any(call[0] in ("POST", "PATCH") for call in FakeGitHub.calls))

    def test_run_status_conclusion_and_repository_are_checked_before_artifacts(self):
        for values in (
            {"event": "push"},
            {"conclusion": "cancelled"},
            {"name": "Other workflow"},
        ):
            with self.subTest(values=values):
                self.write_event(**values)
                with patch("clearship.github_action.GitHub", FakeGitHub):
                    with self.assertRaises(PublishError):
                        publish("token", REPOSITORY, str(self.event_path))
                self.assertEqual(FakeGitHub.calls, [])
                FakeGitHub.calls = []

    def test_report_candidate_conclusion_and_shape_fail_closed(self):
        bad_reports = [
            make_report(candidate="mock-revision"),
            {**make_report(), "unexpected": "data"},
            {**make_report(), "rules": [{"id": "minimum_cases", "passed": True, "required": "@all"}]},
        ]
        for bad in bad_reports:
            with self.subTest(bad=bad):
                FakeGitHub.archive = archive(bad)
                with patch("clearship.github_action.GitHub", FakeGitHub):
                    with self.assertRaises(PublishError):
                        publish("token", REPOSITORY, str(self.event_path))
                self.assertFalse(any(call[0] in ("POST", "PATCH") for call in FakeGitHub.calls))
                FakeGitHub.calls = []

    def test_v2_report_publishes_validated_rules_and_ignores_metadata(self):
        FakeGitHub.archive = archive(make_v2_report())
        self.run_publish()
        body = next(call[2]["body"] for call in FakeGitHub.calls if call[0] == "POST")
        self.assertIn("`weighted_pass_percent`", body)
        self.assertIn("`locked_case_manifest`", body)
        self.assertNotIn("arbitrary untrusted metadata", body)

    def test_v04_held_out_and_policy_change_rules_publish(self):
        report = make_v2_report()
        report["rules"] += [
            {"id": "held_out_minimum_cases", "passed": True, "actual": 4, "required": 2},
            {"id": "held_out_pass_percent", "passed": True, "actual": 75.0, "required": 70},
            {"id": "held_out_disjoint", "passed": True, "case_ids": []},
            {"id": "policy_change", "passed": True, "case_ids": ["min_pass_percent"], "approved_by": "release-owner"},
        ]
        report["held_out"] = {
            "dataset": "held-v1", "evaluator": "protected-job", "total_cases": 4, "passed_cases": 3,
            "gap_percent": 25.0, "max_gap_percent": 10, "gap_warning": True,
        }
        report["held_out_evidence_sha256"] = "4" * 64
        report["approved_policy_sha256"] = "5" * 64
        FakeGitHub.archive = archive(report)
        self.run_publish()
        body = next(call[2]["body"] for call in FakeGitHub.calls if call[0] == "POST")
        self.assertIn("approved by `release-owner`", body)
        self.assertIn("exceeds held-out by 25.0 points", body)
        report["held_out"]["evaluator"] = "bad`id"
        FakeGitHub.archive = archive(report)
        FakeGitHub.calls = []
        with self.assertRaisesRegex(PublishError, "held-out summary"):
            self.run_publish()

    def test_v06_stage_share_budget_and_human_baseline_rules_publish(self):
        report = make_v2_report()
        report["rules"] += [
            {"id": "required_stage", "passed": True, "actual": "shadow", "required": "shadow"},
            {"id": "production_share_percent", "passed": True, "actual": 75.0, "required": 60},
            {"id": "budget:p95_latency_ms", "passed": True, "actual": 900.0, "required": 1000},
            {"id": "budget:cost_per_case_usd", "passed": True, "actual": 0.02, "required": 0.02, "measured_cases": 3},
            {"id": "human_baseline", "passed": True, "actual": 100.0, "required": 90.0, "case_ids": []},
        ]
        FakeGitHub.archive = archive(report)
        self.run_publish()
        body = next(call[2]["body"] for call in FakeGitHub.calls if call[0] == "POST")
        self.assertIn("`required_stage` (actual shadow, required shadow)", body)
        self.assertIn("`budget:p95_latency_ms` (actual 900.0, required 1000)", body)
        self.assertIn("`budget:cost_per_case_usd` (actual 0.02, required 0.02, 3 cases measured)", body)
        report["rules"][-5]["actual"] = "<script>"
        FakeGitHub.archive = archive(report)
        FakeGitHub.calls = []
        with self.assertRaisesRegex(PublishError, "stage rule"):
            self.run_publish()

    def test_v2_report_allows_legacy_rules_for_v1_policy_and_checks_baseline_shape(self):
        report = make_report()
        report.update({
            "schema_version": 2,
        "evidence_schema_version": 2,
            "flaky_case_ids": [],
            "metadata": {},
            "case_manifest_sha256": "3" * 64,
            "case_ids": ["case-1"],
            "baseline_candidate": "b" * 40,
            "baseline_diff": {
                "newly_failing_case_ids": [], "newly_passing_case_ids": [],
                "added_case_ids": ["case-1"], "removed_case_ids": [],
            },
        })
        report["baseline_diff"]["newly_failing_case_ids"] = ["case-1"]
        report["baseline_diff"]["added_case_ids"] = []
        FakeGitHub.archive = archive(report)
        self.run_publish()
        body = [call for call in FakeGitHub.calls if call[0] in ("POST", "PATCH")][-1][2]["body"]
        self.assertIn("- Newly failing: `case-1`", body)
        self.assertIn("- Newly passing: none", body)
        report["baseline_diff"]["newly_failing_case_ids"] = ["<script>"]
        FakeGitHub.archive = archive(report)
        with patch("clearship.github_action.GitHub", FakeGitHub):
            with self.assertRaises(PublishError):
                publish("token", REPOSITORY, str(self.event_path))

    def test_report_schema_version_must_match_evidence_fields(self):
        report = make_v2_report()
        report["evidence_schema_version"] = 1
        FakeGitHub.archive = archive(report)
        with patch("clearship.github_action.GitHub", FakeGitHub):
            with self.assertRaises(PublishError):
                publish("token", REPOSITORY, str(self.event_path))
        report = make_v2_report()
        report["schema_version"] = 1
        FakeGitHub.archive = archive(report)
        with patch("clearship.github_action.GitHub", FakeGitHub):
            with self.assertRaises(PublishError):
                publish("token", REPOSITORY, str(self.event_path))

    def test_v2_report_rejects_unknown_rules_and_conclusion_mismatch(self):
        report = make_v2_report()
        report["rules"].append({"id": "custom:unsafe", "passed": True, "case_ids": []})
        FakeGitHub.archive = archive(report)
        with patch("clearship.github_action.GitHub", FakeGitHub):
            with self.assertRaises(PublishError):
                publish("token", REPOSITORY, str(self.event_path))
        FakeGitHub.archive = archive(make_v2_report("block"))
        with patch("clearship.github_action.GitHub", FakeGitHub):
            with self.assertRaises(PublishError):
                publish("token", REPOSITORY, str(self.event_path))

    def test_missing_artifact_or_malformed_api_comment_fails_closed(self):
        FakeGitHub.archive = b"not a zip"
        with patch("clearship.github_action.GitHub", FakeGitHub):
            with self.assertRaises(PublishError):
                publish("token", REPOSITORY, str(self.event_path))
        FakeGitHub.archive = archive()
        FakeGitHub.comments = [{"id": 1, "user": None, "body": MARKER}]
        self.run_publish()
        self.assertTrue(any(call[0] == "POST" for call in FakeGitHub.calls))
        FakeGitHub.calls = []
        FakeGitHub.comments = [None]
        with patch("clearship.github_action.GitHub", FakeGitHub):
            with self.assertRaises(PublishError):
                publish("token", REPOSITORY, str(self.event_path))

    def test_redirect_drops_credentials_cross_host_and_refuses_http(self):
        redirect = _SafeRedirect()
        request = urllib.request.Request(
            "https://api.example.test/file",
            headers={"Authorization": "Bearer secret", "X-GitHub-Api-Version": "2022-11-28"},
        )
        external = redirect.redirect_request(request, io.BytesIO(), 302, "Found", {}, "https://storage.test/object")
        self.assertNotIn("Authorization", external.headers)
        self.assertNotIn("X-github-api-version", external.headers)
        self.assertIsNone(redirect.redirect_request(request, io.BytesIO(), 302, "Found", {}, "http://storage.test/object"))
