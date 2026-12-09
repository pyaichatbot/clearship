"""Trusted GitHub workflow_run publisher for Clearship decisions.

This module deliberately runs only in a trusted downstream workflow. It never
checks out or executes the pull request's source tree.
"""

import json
import math
import os
import io
import re
import sys
import zlib
import zipfile
import urllib.error
import urllib.parse
import urllib.request

MARKER = "<!-- clearship-decision -->"
MAX_REPORT_BYTES = 1_000_000
MAX_API_BYTES = 2_000_000
MAX_ARTIFACT_BYTES = 10_000_000
TIMEOUT_SECONDS = 10
MAX_COMMENT_CHARS = 65_536
MAX_COMMENT_PAGES = 10
BOT_LOGIN = "github-actions[bot]"
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/@+-]{0,255}", re.ASCII)
_RULE_SHAPES = {
    "minimum_cases": {"id", "passed", "actual", "required"},
    "minimum_pass_percent": {"id", "passed", "actual", "required"},
    "weighted_pass_percent": {"id", "passed", "actual", "required"},
    "minimum_trials": {"id", "passed", "case_ids", "required"},
    "critical_coverage": {"id", "passed", "case_ids"},
    "critical_failures": {"id", "passed", "case_ids"},
    "critical_flaky": {"id", "passed", "case_ids"},
    "held_out_minimum_cases": {"id", "passed", "actual", "required"},
    "held_out_pass_percent": {"id", "passed", "actual", "required"},
    "held_out_disjoint": {"id", "passed", "case_ids"},
    "policy_change": {"id", "passed", "case_ids"},
    "required_stage": {"id", "passed", "actual", "required"},
    "production_share_percent": {"id", "passed", "actual", "required"},
    "human_baseline": {"id", "passed", "actual", "required", "case_ids"},
    "locked_case_manifest": {
        "id", "passed", "expected_sha256", "actual_sha256", "missing_case_ids", "unexpected_case_ids",
    },
}


class PublishError(Exception):
    """A publication precondition or GitHub API operation failed."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise PublishError("decision report contains a duplicate JSON field")
        result[key] = value
    return result


class GitHub:
    def __init__(self, token, repository, api_url=None):
        self.token = token
        self.repository = repository
        self.api_url = (api_url or "https://api.github.com").rstrip("/")

    def request(self, method, path, payload=None):
        url = self.api_url + path
        data = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "Content-Type": "application/json",
                "User-Agent": "clearship-action",
            },
        )
        opener = urllib.request.build_opener(_SafeRedirect())
        try:
            with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
                body = response.read(MAX_API_BYTES + 1)
                if len(body) > MAX_API_BYTES:
                    raise PublishError("GitHub API response exceeded the size limit")
                return response.status, json.loads(body) if body else None
        except urllib.error.HTTPError as error:
            raise PublishError(f"GitHub API returned HTTP {error.code}") from error
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            raise PublishError("GitHub API request failed") from error

    def artifact_bytes(self, run_id, artifact_name):
        _, response = self.request(
            "GET", f"/repos/{self.repository}/actions/runs/{run_id}/artifacts?per_page=100&page=1"
        )
        artifacts = response.get("artifacts") if isinstance(response, dict) else None
        if not isinstance(artifacts, list):
            raise PublishError("GitHub returned an invalid artifact list")
        if any(not isinstance(item, dict) for item in artifacts):
            raise PublishError("GitHub returned an invalid artifact entry")
        matches = [a for a in artifacts if a.get("name") == artifact_name and not a.get("expired")]
        if len(matches) != 1 or not isinstance(matches[0].get("id"), int):
            raise PublishError("upstream run must contain exactly one current decision artifact")
        artifact_id = matches[0]["id"]
        url = self.api_url + f"/repos/{self.repository}/actions/artifacts/{artifact_id}/zip"
        request = urllib.request.Request(
            url,
            headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {self.token}",
                     "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "clearship-action"},
        )
        try:
            with urllib.request.build_opener(_SafeRedirect()).open(request, timeout=TIMEOUT_SECONDS) as response:
                data = response.read(MAX_ARTIFACT_BYTES + 1)
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as error:
            raise PublishError("upstream decision artifact could not be downloaded") from error
        if len(data) > MAX_ARTIFACT_BYTES:
            raise PublishError("upstream decision artifact exceeded the size limit")
        return data


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Do not forward bearer credentials to signed artifact storage URLs."""

    def redirect_request(self, request, fp, code, message, headers, new_url):
        new_parts = urllib.parse.urlparse(new_url)
        old_parts = urllib.parse.urlparse(request.full_url)
        if new_parts.scheme != "https":
            return None
        redirected = super().redirect_request(request, fp, code, message, headers, new_url)
        if redirected is not None:
            if new_parts.netloc != old_parts.netloc:
                for collection in (redirected.headers, redirected.unredirected_hdrs):
                    for header in list(collection):
                        if header.lower() in ("authorization", "x-github-api-version"):
                            redirected.remove_header(header)
        return redirected


def _read_event(path):
    try:
        with open(path, encoding="utf-8") as handle:
            event = json.load(handle)
    except (OSError, ValueError) as error:
        raise PublishError("cannot read the GitHub event payload") from error
    run = event.get("workflow_run") if isinstance(event, dict) else None
    if not isinstance(run, dict):
        raise PublishError("publisher requires a workflow_run event")
    prs = run.get("pull_requests")
    if not isinstance(prs, list) or len(prs) != 1:
        raise PublishError("upstream run must be associated with exactly one pull request")
    pr = prs[0]
    if not isinstance(pr, dict) or type(pr.get("number")) is not int:
        raise PublishError("upstream pull request association is invalid")
    if not isinstance(pr.get("head"), dict) or not isinstance(pr["head"].get("sha"), str):
        raise PublishError("upstream pull request association has no head revision")
    head_sha = run.get("head_sha")
    if not isinstance(head_sha, str) or not head_sha:
        raise PublishError("upstream run has no tested head revision")
    run_id = run.get("id")
    if not isinstance(run_id, int):
        raise PublishError("upstream workflow run has no valid run ID")
    return run, pr, head_sha, run_id


def _render_report(report):
    """Render the bounded, validated report fields; metadata stays inert."""
    candidate = report.get("candidate")
    if not isinstance(candidate, str) or not re.fullmatch(r"[0-9a-fA-F]{40,64}", candidate):
        raise PublishError("decision report candidate is not a full Git revision")
    for field in ("dataset", "evaluator"):
        if not isinstance(report.get(field), str) or not _IDENTIFIER.fullmatch(report[field]):
            raise PublishError(f"decision report {field} is invalid")
    total, passed = report.get("total_cases"), report.get("passed_cases")
    rules, failed = report.get("rules"), report.get("failed_case_ids")
    if type(total) is not int or type(passed) is not int or not 0 <= passed <= total:
        raise PublishError("decision report case counts are invalid")
    if not isinstance(rules, list) or len(rules) > 100 or not isinstance(failed, list) or len(failed) > 10000:
        raise PublishError("decision report contains invalid rule or failure lists")
    evidence_v2 = type(report.get("schema_version")) is int and report["schema_version"] == 2
    failed = _case_ids(failed)
    if total - passed != len(failed):
        raise PublishError("decision report counts do not match its failed case IDs")
    lines = [f"{MARKER}", "", f"## Clearship — {report['decision'].upper()}", "",
             f"Candidate: `{candidate}`", "", f"Dataset: `{report['dataset']}` · Evaluator: `{report['evaluator']}`",
             "", f"Cases passed: {passed}/{total}", ""]
    for rule in rules:
        if not isinstance(rule, dict) or not isinstance(rule.get("id"), str):
            raise PublishError("decision report contains an invalid rule")
        rule_id = rule["id"]
        prefix = next((name for name in ("severity:", "slice:", "budget:") if rule_id.startswith(name)), None)
        if not (_IDENTIFIER.fullmatch(rule_id) or evidence_v2 and prefix and _IDENTIFIER.fullmatch(rule_id[len(prefix):])):
            raise PublishError("decision report contains an invalid rule")
        if type(rule.get("passed")) is not bool:
            raise PublishError("decision report contains an invalid rule result")
        allowed = _RULE_SHAPES.get(rule_id)
        if evidence_v2 and rule_id.startswith("severity:"):
            allowed = {"id", "passed", "actual", "required", "case_ids"}
        if evidence_v2 and rule_id.startswith("slice:"):
            allowed = {"id", "passed", "actual", "required", "total_cases", "min_cases", "failed_case_ids"}
        if evidence_v2 and rule_id in ("budget:p95_latency_ms", "budget:cost_per_case_usd"):
            allowed = {"id", "passed", "actual", "required"} | ({"measured_cases"} & rule.keys())
        if rule_id == "policy_change" and "approved_by" in rule:
            allowed = _RULE_SHAPES["policy_change"] | {"approved_by"}
        if allowed is None or rule.keys() != allowed:
            raise PublishError("decision report contains an unsupported rule shape")
        detail = ""
        if rule_id in ("critical_coverage", "critical_failures", "critical_flaky") or (
            evidence_v2 and rule_id in ("held_out_disjoint", "policy_change")
        ):
            detail = ", ".join(f"`{value}`" for value in _case_ids(rule.get("case_ids")))
            if "approved_by" in rule:
                if not isinstance(rule["approved_by"], str) or not _IDENTIFIER.fullmatch(rule["approved_by"]):
                    raise PublishError("decision report contains an invalid approver")
                detail += f"; approved by `{rule['approved_by']}`"
        elif rule_id in ("minimum_cases", "minimum_pass_percent") or (
            evidence_v2 and rule_id in (
                "minimum_trials", "weighted_pass_percent", "held_out_minimum_cases", "held_out_pass_percent",
                "production_share_percent", "budget:p95_latency_ms", "budget:cost_per_case_usd",
            )
        ):
            if rule_id == "minimum_trials":
                required = rule["required"]
                if type(required) is not int or required < 1:
                    raise PublishError("decision report contains invalid rule thresholds")
                ids = _case_ids(rule["case_ids"])
                detail = f"requires {required} trials"
                if ids:
                    detail += " for " + ", ".join(f"`{value}`" for value in ids)
            else:
                actual, required = _rule_numbers(rule, allow_none=rule_id != "minimum_cases" and rule_id != "held_out_minimum_cases")
                detail = f"actual {actual}, required {required}"
                if "measured_cases" in rule:
                    if type(rule["measured_cases"]) is not int or rule["measured_cases"] < 1:
                        raise PublishError("decision report contains invalid rule thresholds")
                    detail += f", {rule['measured_cases']} cases measured"
        elif evidence_v2 and rule_id == "human_baseline":
            actual, required = rule.get("actual"), rule.get("required")
            if any(not (value is None or type(value) in (int, float) and math.isfinite(value)) for value in (actual, required)):
                raise PublishError("decision report contains invalid rule thresholds")
            ids = _case_ids(rule.get("case_ids"))
            detail = f"actual {actual}, required {required}" + ("; human passed, candidate failed: " + ", ".join(f"`{value}`" for value in ids) if ids else "")
        elif evidence_v2 and rule_id == "required_stage":
            if rule.get("actual") not in (None, "offline", "shadow") or rule.get("required") not in ("offline", "shadow"):
                raise PublishError("decision report contains an invalid stage rule")
            detail = f"actual {rule['actual'] or 'none'}, required {rule['required']}"
        elif evidence_v2 and rule_id == "locked_case_manifest":
            missing = _case_ids(rule.get("missing_case_ids"))
            unexpected = _case_ids(rule.get("unexpected_case_ids"))
            for field in ("expected_sha256", "actual_sha256"):
                digest = rule.get(field)
                if digest is not None and (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
                    raise PublishError("decision report contains an invalid case manifest digest")
            detail = ", ".join(f"`{value}`" for value in missing + unexpected)
        elif evidence_v2 and (rule_id.startswith("severity:") or rule_id.startswith("slice:")):
            prefix = "severity:" if rule_id.startswith("severity:") else "slice:"
            if not _IDENTIFIER.fullmatch(rule_id[len(prefix):]):
                raise PublishError("decision report contains an invalid rule identifier")
            actual, required = _rule_numbers(rule, allow_none=True)
            field = "case_ids" if prefix == "severity:" else "failed_case_ids"
            ids = _case_ids(rule.get(field))
            if prefix == "slice:" and any(type(rule.get(key)) is not int or rule[key] < 0 for key in ("total_cases", "min_cases")):
                raise PublishError("decision report contains invalid slice counts")
            detail = f"actual {actual}, required {required}; " + ", ".join(f"`{value}`" for value in ids)
        else:
            raise PublishError("decision report contains an unsupported rule shape")
        result = "PASS" if rule["passed"] else "BLOCK"
        lines.append(f"- **{result}** `{rule_id}`" + (f" ({detail})" if detail else ""))
    if failed:
        lines.extend(["", "Failed cases: " + ", ".join(f"`{value}`" for value in failed)])
    diff = report.get("baseline_diff") if evidence_v2 else None
    if diff is not None:
        # Advisory only; IDs pass the same identifier check as every other case list.
        lines.extend(["", "Baseline diff (advisory):"])
        for label, field in (("Newly failing", "newly_failing_case_ids"), ("Newly passing", "newly_passing_case_ids")):
            ids = _case_ids(diff.get(field) if isinstance(diff, dict) else None)
            lines.append(f"- {label}: " + (", ".join(f"`{value}`" for value in ids) or "none"))
    held_out = report.get("held_out") if evidence_v2 else None
    if (
        isinstance(held_out, dict) and held_out.get("gap_warning") is True
        and type(held_out.get("gap_percent")) in (int, float) and type(held_out.get("max_gap_percent")) is int
    ):
        lines.extend(["", f"Warning: dev pass rate exceeds held-out by {held_out['gap_percent']} points "
                      f"(limit {held_out['max_gap_percent']})."])
    rule_ids = [rule.get("id") if isinstance(rule, dict) else None for rule in rules]
    if len(set(rule_ids)) != len(rule_ids):
        raise PublishError("decision report contains duplicate rules")
    expected_rule_ids = ["minimum_cases", "minimum_pass_percent", "critical_coverage", "critical_failures"]
    if not evidence_v2 and rule_ids != expected_rule_ids:
        raise PublishError("decision report rules do not match the supported policy contract")
    if evidence_v2 and not (
        rule_ids == expected_rule_ids
        or all(rule_id in rule_ids for rule_id in (
            "minimum_cases", "weighted_pass_percent", "critical_coverage", "critical_failures", "critical_flaky"
        ))
    ):
        raise PublishError("decision report rules do not match the supported v2 policy contract")
    if all(rule["passed"] for rule in rules) != (report["decision"] == "pass"):
        raise PublishError("decision does not match its rule results")
    body = "\n".join(lines) + "\n"
    if len(body) > MAX_COMMENT_CHARS:
        raise PublishError("rendered decision exceeds GitHub's comment size limit")
    return body


def _case_ids(values):
    if not isinstance(values, list) or len(values) > 10000 or any(
        not isinstance(value, str) or not _IDENTIFIER.fullmatch(value) for value in values
    ):
        raise PublishError("decision report contains invalid case IDs")
    return values


def _rule_numbers(rule, allow_none=False):
    actual, required = rule.get("actual"), rule.get("required")
    if not (actual is None and allow_none or type(actual) in (int, float)) or type(required) not in (int, float):
        raise PublishError("decision report contains invalid rule thresholds")
    if any(isinstance(value, float) and not math.isfinite(value) for value in (actual, required) if value is not None):
        raise PublishError("decision report contains a non-finite rule value")
    return actual, required


def publish(token, repository, event_path, artifact_name="clearship-decision", workflow_name="Clearship Gate", api_url=None):
    """Validate the upstream run and upsert a bot-owned PR comment."""
    if not isinstance(token, str) or not token:
        raise PublishError("a GitHub token is required")
    if not isinstance(repository, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise PublishError("GitHub repository name is invalid")
    run, association, run_head_sha, run_id = _read_event(event_path)
    if not isinstance(artifact_name, str) or not artifact_name or len(artifact_name) > 128:
        raise PublishError("artifact name is invalid")
    if run.get("name") != workflow_name or run.get("event") != "pull_request":
        raise PublishError("upstream run is not the configured pull request gate")
    if run.get("status") != "completed" or run.get("conclusion") not in ("success", "failure"):
        raise PublishError("upstream gate run is not completed with a supported conclusion")
    run_repository = run.get("repository")
    if not isinstance(run_repository, dict) or run_repository.get("full_name") != repository:
        raise PublishError("upstream run belongs to a different repository")
    if association.get("head", {}).get("sha") != run_head_sha:
        raise PublishError("upstream pull request association does not match the tested revision")
    api = GitHub(token, repository, api_url)
    archive = api.artifact_bytes(run_id, artifact_name)
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            names = zipped.namelist()
            if names != ["clearship-report.json"]:
                raise PublishError("artifact must contain one fixed-name JSON report")
            for info in zipped.infolist():
                if info.filename != "clearship-report.json":
                    raise PublishError("artifact contains an unexpected file")
                if info.file_size > MAX_REPORT_BYTES:
                    raise PublishError("artifact report exceeded the size limit")
            report = json.loads(zipped.read("clearship-report.json"), object_pairs_hook=_unique_object)
    except PublishError:
        raise
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError, ValueError, OSError,
            RuntimeError, NotImplementedError, zlib.error) as error:
        raise PublishError("upstream decision artifact is invalid") from error
    if not isinstance(report, dict) or report.get("decision") not in ("pass", "block"):
        raise PublishError("decision report must contain a pass or block decision")
    if type(report.get("schema_version")) is not int or report["schema_version"] not in (1, 2):
        raise PublishError("decision report uses an unsupported schema version")
    expected_fields = {
        "schema_version", "decision", "candidate", "dataset", "evaluator", "total_cases",
        "passed_cases", "rules", "failed_case_ids", "policy_sha256", "evidence_sha256",
    }
    evidence_v2 = report["schema_version"] == 2
    if evidence_v2 and report.get("evidence_schema_version") != 2:
        raise PublishError("schema v2 decision report requires schema v2 evidence")
    if evidence_v2:
        expected_fields |= {
            "evidence_schema_version", "flaky_case_ids", "metadata", "case_manifest_sha256", "case_ids",
        }
        optional_fields = {
            "baseline_diff", "baseline_candidate", "held_out", "held_out_evidence_sha256", "approved_policy_sha256",
            "human_baseline_evidence_sha256",
        }
        if not expected_fields <= report.keys() or report.keys() - expected_fields - optional_fields:
            raise PublishError("decision report fields do not match the supported v2 contract")
        if "baseline_candidate" in report and (
            not isinstance(report["baseline_candidate"], str)
            or not _IDENTIFIER.fullmatch(report["baseline_candidate"])
        ):
            raise PublishError("decision report baseline candidate is invalid")
        if "baseline_diff" in report:
            diff = report["baseline_diff"]
            diff_fields = {"newly_failing_case_ids", "newly_passing_case_ids", "added_case_ids", "removed_case_ids"}
            if not isinstance(diff, dict) or diff.keys() != diff_fields:
                raise PublishError("decision report baseline diff is invalid")
            for value in diff.values():
                _case_ids(value)
        for field in ("held_out_evidence_sha256", "approved_policy_sha256", "human_baseline_evidence_sha256"):
            if field in report and (not isinstance(report[field], str) or not re.fullmatch(r"[0-9a-f]{64}", report[field])):
                raise PublishError("decision report contains an invalid input digest")
        if ("held_out" in report) != ("held_out_evidence_sha256" in report):
            raise PublishError("decision report held-out fields are inconsistent")
        if "held_out" in report:
            held_out = report["held_out"]
            fields = {"dataset", "evaluator", "total_cases", "passed_cases", "gap_percent", "max_gap_percent", "gap_warning"}
            if (
                not isinstance(held_out, dict)
                or held_out.keys() != fields
                or any(not isinstance(held_out[key], str) or not _IDENTIFIER.fullmatch(held_out[key]) for key in ("dataset", "evaluator"))
                or any(type(held_out[key]) is not int or held_out[key] < 0 for key in ("total_cases", "passed_cases"))
                or type(held_out["gap_percent"]) not in (int, float)
                or not math.isfinite(held_out["gap_percent"])
                or not (held_out["max_gap_percent"] is None or type(held_out["max_gap_percent"]) is int)
                or type(held_out["gap_warning"]) is not bool
            ):
                raise PublishError("decision report held-out summary is invalid")
        if not isinstance(report["metadata"], dict) or len(report["metadata"]) > 10000:
            raise PublishError("decision report metadata is invalid")
        if not isinstance(report["case_manifest_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", report["case_manifest_sha256"]):
            raise PublishError("decision report contains an invalid case manifest digest")
        case_ids = _case_ids(report["case_ids"])
        flaky_ids = _case_ids(report["flaky_case_ids"])
        failed_ids = _case_ids(report["failed_case_ids"])
        if (
            len(set(case_ids)) != len(case_ids)
            or len(case_ids) != report["total_cases"]
            or not set(failed_ids) <= set(case_ids)
            or not set(flaky_ids) <= set(case_ids)
        ):
            raise PublishError("decision report case lists are inconsistent")
    elif report.keys() != expected_fields:
        raise PublishError("decision report fields do not match the supported contract")
    if any(not isinstance(report.get(field), str) or not re.fullmatch(r"[0-9a-f]{64}", report[field])
           for field in ("policy_sha256", "evidence_sha256")):
        raise PublishError("decision report contains an invalid input digest")
    candidate = report.get("candidate")
    if not isinstance(candidate, str) or not candidate:
        raise PublishError("decision report has no evaluated candidate")

    if candidate != run_head_sha:
        raise PublishError("report candidate does not match the associated tested revision")
    expected_conclusion = "success" if report["decision"] == "pass" else "failure"
    if run.get("conclusion") != expected_conclusion:
        raise PublishError("upstream run conclusion does not match the Clearship decision")

    number = association["number"]
    body = _render_report(report)
    matches, exhausted = [], False
    for page in range(1, MAX_COMMENT_PAGES + 1):
        _, comments = api.request("GET", f"/repos/{repository}/issues/{number}/comments?per_page=100&page={page}")
        if not isinstance(comments, list):
            raise PublishError("GitHub returned an invalid comment list")
        if any(not isinstance(item, dict) for item in comments):
            raise PublishError("GitHub returned an invalid comment entry")
        matches.extend(
            item for item in comments
            if isinstance(item.get("user"), dict)
            and item["user"].get("login") == BOT_LOGIN
            and item["user"].get("type") == "Bot"
            and isinstance(item.get("body"), str)
            and item["body"].startswith(MARKER)
            and type(item.get("id")) is int
        )
        if len(comments) < 100:
            break
        if page == MAX_COMMENT_PAGES:
            exhausted = True
    if exhausted:
        raise PublishError("comment scan limit reached; refusing an ambiguous upsert")
    if len(matches) > 1:
        raise PublishError("multiple bot-owned Clearship comments found; refusing ambiguous update")
    _, pr = api.request("GET", f"/repos/{repository}/pulls/{number}")
    if not isinstance(pr, dict) or not isinstance(pr.get("head"), dict):
        raise PublishError("GitHub returned an invalid pull request")
    if pr.get("state") != "open" or pr["head"].get("sha") != run_head_sha:
        raise PublishError("pull request is closed or has advanced since the decision was produced")
    if matches:
        api.request("PATCH", f"/repos/{repository}/issues/comments/{matches[0]['id']}", {"body": body})
    else:
        api.request("POST", f"/repos/{repository}/issues/{number}/comments", {"body": body})


def main():
    try:
        publish(
            os.environ["INPUT_TOKEN"],
            os.environ["GITHUB_REPOSITORY"],
            os.environ["GITHUB_EVENT_PATH"],
            os.environ.get("INPUT_ARTIFACT_NAME", "clearship-decision"),
            os.environ.get("INPUT_WORKFLOW_NAME", "Clearship Gate"),
            os.environ.get("GITHUB_API_URL"),
        )
    except (KeyError, PublishError) as error:
        print(f"clearship: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
