"""Command-line entry point shared by local runs and CI."""

import argparse
import hashlib
import importlib.metadata
import json
import math
import re
import sys
import tomllib
from pathlib import Path

from clearship import adapters
from clearship.policy import Evidence, InputError, Policy, evaluate

_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:/@+-]{0,255}", re.ASCII)


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise InputError(f"duplicate JSON field: {key}")
        value[key] = item
    return value


def _reject_constant(value):
    raise InputError(f"invalid JSON constant: {value}")


def _finite_float(value):
    parsed = float(value)
    if not math.isfinite(parsed):
        raise InputError("JSON numbers must be finite")
    return parsed


def _markdown(report):
    lines = [f"## Clearship — {report['decision'].upper()}", ""]
    if report["decision"] == "error":
        return "\n".join(lines + ["Check the JSON report or CI logs for input errors.", ""])
    lines.extend(
        [
            f"Candidate: `{report['candidate']}`",
            "",
            f"Dataset: `{report['dataset']}` · Evaluator: `{report['evaluator']}`",
            "",
            f"Cases passed: {report['passed_cases']}/{report['total_cases']}",
            "",
        ]
    )
    for rule in report["rules"]:
        result = "PASS" if rule["passed"] else "BLOCK"
        ids = rule.get("case_ids", rule.get("failed_case_ids", []))
        detail = ", ".join(f"`{case}`" for case in ids)
        if rule.get("id") == "locked_case_manifest":
            ids = rule.get("missing_case_ids", []) + rule.get("unexpected_case_ids", [])
            detail = ", ".join(f"`{case}`" for case in ids) or "case IDs must match the locked manifest"
        if "required" in rule:
            if "actual" in rule:
                detail = f"actual {rule['actual']}, required {rule['required']}"
            else:
                suffix = f" for {detail}" if detail else ""
                detail = f"requires {rule['required']} trials{suffix}"
        suffix = f" ({detail})" if detail else ""
        lines.append(f"- **{result}** `{rule['id']}`{suffix}")
    if report["failed_case_ids"]:
        failed = ", ".join(f"`{case}`" for case in report["failed_case_ids"])
        lines.extend(["", f"Failed cases: {failed}"])
    return "\n".join(lines) + "\n"


def _load_json(data):
    return json.loads(
        data, object_pairs_hook=_unique_object, parse_constant=_reject_constant, parse_float=_finite_float
    )


def _adapt(args):
    try:
        data = _load_json(args.input.read_bytes())
        if args.tool == "promptfoo":
            if args.scorer is not None:
                raise InputError("--scorer applies only to inspect")
            evidence = adapters.promptfoo(data, args.candidate, args.dataset, args.evaluator)
        else:
            evidence = adapters.inspect(data, args.candidate, args.dataset, args.evaluator, args.scorer)
        encoded = json.dumps(evidence, indent=2) + "\n"
        if args.output is None:
            sys.stdout.write(encoded)
        else:
            args.output.write_text(encoded, encoding="utf-8")
    except RecursionError:
        print("clearship: input JSON is nested too deeply", file=sys.stderr)
        return 2
    except (OSError, ValueError) as error:
        print(f"clearship: {error}", file=sys.stderr)
        return 2
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check agent release evidence.")
    try:
        version = importlib.metadata.version("clearship")
    except importlib.metadata.PackageNotFoundError:
        version = "unknown (not installed)"
    parser.add_argument("--version", action="version", version=f"clearship {version}")
    subcommands = parser.add_subparsers(dest="command", required=True)
    check = subcommands.add_parser("check", help="evaluate candidate evidence against a policy")
    check.add_argument("--policy", type=Path, required=True)
    check.add_argument("--evidence", type=Path, required=True)
    check.add_argument("--candidate", required=True, help="expected evaluated revision from CI")
    check.add_argument("--report", type=Path, help="write JSON report, defaults to stdout")
    check.add_argument("--markdown", type=Path, help="also write a Markdown report")
    check.add_argument("--baseline", type=Path, help="last approved JSON report for case-level regression diff")
    check.add_argument("--report-only", action="store_true", help="return 0 on a policy block")
    adapt = subcommands.add_parser("adapt", help="convert eval-tool output into schema v2 evidence")
    adapt.add_argument("tool", choices=["promptfoo", "inspect"])
    adapt.add_argument("--input", type=Path, required=True, help="promptfoo results.json or Inspect JSON log")
    adapt.add_argument("--candidate", required=True, help="evaluated revision")
    adapt.add_argument("--dataset", required=True, help="dataset identifier, matching the policy")
    adapt.add_argument("--evaluator", required=True, help="evaluator identifier and version")
    adapt.add_argument("--scorer", help="Inspect scorer name when a sample has several")
    adapt.add_argument("--output", type=Path, help="write evidence JSON, defaults to stdout")
    args = parser.parse_args(argv)
    if args.command == "adapt":
        return _adapt(args)
    try:
        inputs = {args.policy.resolve(), args.evidence.resolve()}
        if args.baseline is not None:
            inputs.add(args.baseline.resolve())
        outputs = [path.resolve() for path in (args.report, args.markdown) if path is not None]
        if len(set(outputs)) != len(outputs) or inputs.intersection(outputs):
            raise InputError("report paths must be distinct from each other and from inputs")
    except (InputError, OSError, RuntimeError) as error:
        print(f"clearship: {error}", file=sys.stderr)
        return 2

    try:
        policy_bytes = args.policy.read_bytes()
        evidence_bytes = args.evidence.read_bytes()
        policy = Policy.parse(tomllib.loads(policy_bytes.decode("utf-8")))
        evidence = Evidence.parse(
            json.loads(
                evidence_bytes,
                object_pairs_hook=_unique_object,
                parse_constant=_reject_constant,
                parse_float=_finite_float,
            )
        )
        report = evaluate(policy, evidence, args.candidate)
        if args.baseline is not None:
            if evidence.schema_version != 2:
                raise InputError("--baseline requires schema v2 evidence")
            baseline = json.loads(
                args.baseline.read_bytes(),
                object_pairs_hook=_unique_object,
                parse_constant=_reject_constant,
                parse_float=_finite_float,
            )
            if (
                not isinstance(baseline, dict)
                or type(baseline.get("schema_version")) is not int
                or baseline.get("schema_version") != 2
                or baseline.get("evidence_schema_version") != 2
                or baseline.get("decision") != "pass"
                or baseline.get("dataset") != report["dataset"]
                or not isinstance(baseline.get("candidate"), str)
                or not _ID.fullmatch(baseline["candidate"])
                or not isinstance(report.get("case_ids"), list)
            ):
                raise InputError("baseline must be a passing report for the same dataset")
            previous = baseline.get("failed_case_ids")
            baseline_ids = baseline.get("case_ids")
            if (
                not isinstance(previous, list)
                or any(not isinstance(case, str) for case in previous)
                or not isinstance(baseline_ids, list)
                or any(not isinstance(case, str) or not _ID.fullmatch(case) for case in baseline_ids)
                or any(not _ID.fullmatch(case) for case in previous if isinstance(case, str))
                or len(set(baseline_ids)) != len(baseline_ids)
                or not set(previous) <= set(baseline_ids)
            ):
                raise InputError("baseline must be a schema v2 report with valid failed_case_ids and case_ids")
            current = set(report["failed_case_ids"])
            old = set(previous)
            known = set(report.get("case_ids", [])) & set(baseline_ids)
            newly_failing = sorted((current - old) & known)
            newly_passing = sorted((old - current) & known)
            report["baseline_diff"] = {
                "newly_failing_case_ids": newly_failing,
                "newly_passing_case_ids": newly_passing,
                "added_case_ids": sorted(set(report.get("case_ids", [])) - set(baseline_ids)),
                "removed_case_ids": sorted(set(baseline_ids) - set(report.get("case_ids", []))),
            }
            report["baseline_candidate"] = baseline.get("candidate")
        report["policy_sha256"] = hashlib.sha256(policy_bytes).hexdigest()
        report["evidence_sha256"] = hashlib.sha256(evidence_bytes).hexdigest()
    except RecursionError:
        message = "input JSON is nested too deeply"
        print(f"clearship: {message}", file=sys.stderr)
        report = {"schema_version": 1, "decision": "error", "error": message}
    except (OSError, ValueError) as error:
        print(f"clearship: {error}", file=sys.stderr)
        report = {"schema_version": 1, "decision": "error", "error": str(error)}

    try:
        encoded = json.dumps(report, indent=2, sort_keys=True) + "\n"
        if args.report is None:
            sys.stdout.write(encoded)
        else:
            args.report.write_text(encoded, encoding="utf-8")
        if args.markdown is not None:
            args.markdown.write_text(_markdown(report), encoding="utf-8")
    except OSError as error:
        print(f"clearship: {error}", file=sys.stderr)
        return 2

    if report["decision"] == "error":
        return 2
    return int(report["decision"] == "block" and not args.report_only)
