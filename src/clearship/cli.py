"""Command-line entry point shared by local runs and CI."""

import argparse
import hashlib
import json
import sys
import tomllib
from pathlib import Path

from clearship.policy import Evidence, InputError, Policy, evaluate


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise InputError(f"duplicate JSON field: {key}")
        value[key] = item
    return value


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
        detail = ", ".join(f"`{case}`" for case in rule.get("case_ids", []))
        if "required" in rule:
            detail = f"actual {rule['actual']}, required {rule['required']}"
        suffix = f" ({detail})" if detail else ""
        lines.append(f"- **{result}** `{rule['id']}`{suffix}")
    if report["failed_case_ids"]:
        failed = ", ".join(f"`{case}`" for case in report["failed_case_ids"])
        lines.extend(["", f"Failed cases: {failed}"])
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check agent release evidence.")
    subcommands = parser.add_subparsers(dest="command", required=True)
    check = subcommands.add_parser("check", help="evaluate candidate evidence against a policy")
    check.add_argument("--policy", type=Path, required=True)
    check.add_argument("--evidence", type=Path, required=True)
    check.add_argument("--candidate", required=True, help="expected evaluated revision from CI")
    check.add_argument("--report", type=Path, help="write JSON report, defaults to stdout")
    check.add_argument("--markdown", type=Path, help="also write a Markdown report")
    check.add_argument("--report-only", action="store_true", help="return 0 on a policy block")
    args = parser.parse_args(argv)
    try:
        inputs = {args.policy.resolve(), args.evidence.resolve()}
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
        evidence = Evidence.parse(json.loads(evidence_bytes, object_pairs_hook=_unique_object))
        report = evaluate(policy, evidence, args.candidate)
        report["policy_sha256"] = hashlib.sha256(policy_bytes).hexdigest()
        report["evidence_sha256"] = hashlib.sha256(evidence_bytes).hexdigest()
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
