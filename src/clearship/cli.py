"""Command-line entry point shared by local runs and CI."""

import argparse
import dataclasses
import csv
import io
import hashlib
import json
import math
import re
import sys
import tomllib
from importlib import resources
from pathlib import Path

from fractions import Fraction

from clearship import __version__, adapters, manifest
from clearship.policy import Evidence, InputError, Policy, evaluate, loosenings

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
                if "measured_cases" in rule:
                    detail += f", {rule['measured_cases']} cases measured"
            else:
                suffix = f" for {detail}" if detail else ""
                detail = f"requires {rule['required']} trials{suffix}"
        if rule.get("approved_by"):
            detail += f"; approved by `{rule['approved_by']}`"
        suffix = f" ({detail})" if detail else ""
        lines.append(f"- **{result}** `{rule['id']}`{suffix}")
    held_out = report.get("held_out")
    if held_out and held_out["gap_warning"]:
        lines.extend(["", f"Warning: dev pass rate exceeds held-out by {held_out['gap_percent']} points (limit {held_out['max_gap_percent']})."])
    if report["failed_case_ids"]:
        failed = ", ".join(f"`{case}`" for case in report["failed_case_ids"])
        lines.extend(["", f"Failed cases: {failed}"])
    return "\n".join(lines) + "\n"


def _load_json(data):
    return json.loads(
        data, object_pairs_hook=_unique_object, parse_constant=_reject_constant, parse_float=_finite_float
    )


def _doctor(args):
    """Print one ok/fail line per check; exit 2 when any check fails."""
    import clearship

    problems = 0

    def line(ok, message):
        nonlocal problems
        problems += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {message}")

    line(sys.version_info >= (3, 11), f"Python {sys.version.split()[0]} (3.11 or later required)")
    line(True, f"clearship {__version__} from {Path(clearship.__file__).parent}")
    policy = evidence = None
    if args.policy is not None:
        try:
            policy = Policy.parse(tomllib.loads(args.policy.read_bytes().decode("utf-8")))
            line(True, f"policy {args.policy}: schema v{policy.schema_version}, dataset {policy.dataset}")
        except (OSError, ValueError) as error:
            line(False, f"policy {args.policy}: {error}")
    if args.evidence is not None:
        try:
            evidence = Evidence.parse(_load_json(args.evidence.read_bytes()))
            line(True, f"evidence {args.evidence}: schema v{evidence.schema_version}, {len(evidence.cases)} cases, candidate {evidence.candidate}")
        except (OSError, ValueError, RecursionError) as error:
            line(False, f"evidence {args.evidence}: {error}")
    if policy is not None and evidence is not None:
        candidate = args.candidate or evidence.candidate
        if args.candidate is None:
            print("note no --candidate given; using the evidence candidate, which CI must not do")
        try:
            if policy.held_out is not None or policy.human_baseline is not None:
                print("note held-out and human-baseline evidence are not checked here")
                policy = dataclasses.replace(policy, held_out=None, human_baseline=None)
            decision = evaluate(policy, evidence, candidate)["decision"]
            line(True, f"policy and evidence are compatible; the check would return {decision}")
        except ValueError as error:
            line(False, f"policy and evidence: {error}")
    return 2 if problems else 0


_ROW_OPTIONS = ("id_field", "pass_field", "score_field", "min_score", "severity_field", "slices_field")
_PRESETS = resources.files("clearship") / "presets"
_PRESET_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}", re.ASCII)


def _field_map(args):
    """Fill row options from --preset or --mapping; explicit flags override the file."""
    if args.preset is not None and args.mapping is not None:
        raise InputError("give --preset or --mapping, not both")
    if args.preset is None and args.mapping is None:
        return
    if args.tool != "rows":
        raise InputError("--preset and --mapping apply only to rows")
    if args.preset is not None:
        available = sorted(item.name[:-5] for item in _PRESETS.iterdir() if item.name.endswith(".toml")) if _PRESETS.is_dir() else []
        if not _PRESET_NAME.fullmatch(args.preset) or args.preset not in available:
            raise InputError(f"unknown preset {args.preset!r}; available: {', '.join(available) or 'none'}")
        label, text = f"preset {args.preset}", (_PRESETS / f"{args.preset}.toml").read_text(encoding="utf-8")
    else:
        label, text = f"mapping {args.mapping}", args.mapping.read_text(encoding="utf-8")
    try:
        mapping = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise InputError(f"{label} is not valid TOML: {error}") from None
    unknown = mapping.keys() - set(_ROW_OPTIONS) - {"tool"}
    if unknown:
        raise InputError(f"{label} may contain only tool, {', '.join(_ROW_OPTIONS)}; unknown: {', '.join(sorted(unknown))}")
    for name in _ROW_OPTIONS:
        value = mapping.get(name)
        if value is not None and getattr(args, name) is None:
            if name == "min_score" and type(value) in (int, float):
                value = str(value)
            if not isinstance(value, str):
                raise InputError(f"{label}: {name} must be a string")
            setattr(args, name, value)


def _adapt(args):
    try:
        row_options = _ROW_OPTIONS
        _field_map(args)
        label_options = ("severity_field", "slices_field") if args.tool == "langfuse" else ()
        if args.tool != "rows" and any(getattr(args, name) is not None for name in row_options if name not in label_options):
            raise InputError("--id-field and the other row options apply only to rows")
        if args.tool != "langfuse" and args.require:
            raise InputError("--require applies only to langfuse")
        if args.tool == "rows":
            if args.id_field is None:
                raise InputError("rows needs --id-field")
            raw = args.input.read_bytes()
            suffix = args.input.suffix.lower()
            if suffix == ".csv":
                records = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
            elif suffix == ".jsonl":
                records = [_load_json(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
            else:
                records = _load_json(raw)
            min_score = None
            if args.min_score is not None:
                try:
                    min_score = Fraction(args.min_score)
                except (ValueError, ZeroDivisionError):
                    raise InputError("--min-score must be a decimal number") from None
            evidence = adapters.rows(
                records, args.candidate, args.dataset, args.evaluator, args.id_field, args.pass_field,
                args.score_field, min_score, args.severity_field, args.slices_field, text=suffix == ".csv",
            )
        elif args.tool == "langfuse":
            if args.scorer is not None:
                raise InputError("--scorer applies only to inspect")
            evidence = adapters.langfuse(
                _load_json(args.input.read_bytes()), args.candidate, args.dataset, args.evaluator,
                [adapters.langfuse_requirement(rule) for rule in args.require], args.severity_field, args.slices_field,
            )
        elif args.tool == "deepeval":
            if args.scorer is not None:
                raise InputError("--scorer applies only to inspect")
            evidence = adapters.deepeval(_load_json(args.input.read_bytes()), args.candidate, args.dataset, args.evaluator)
        elif args.tool == "promptfoo":
            data = _load_json(args.input.read_bytes())
            if args.scorer is not None:
                raise InputError("--scorer applies only to inspect")
            evidence = adapters.promptfoo(data, args.candidate, args.dataset, args.evaluator)
        else:
            if args.input.suffix.lower() == ".eval":
                raise InputError(
                    "this is a binary .eval log; run Inspect with --log-format json, "
                    "or convert it with `inspect log convert --to json --output-dir <dir>`"
                )
            evidence = adapters.inspect(
                _load_json(args.input.read_bytes()), args.candidate, args.dataset, args.evaluator, args.scorer
            )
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


def _manifest(args):
    try:
        if args.action == "create":
            behavior = {}
            for item in args.behavior:
                name, sep, path = item.partition("=")
                if not sep or not path or name in behavior:
                    raise InputError(f"--behavior {item!r} must be a unique NAME=PATH")
                behavior[name] = Path(path)
            value = manifest.build(
                artifact=args.artifact_digest or args.artifact, behavior=behavior, model_id=args.model_id,
                policy=args.policy, evidence=args.evidence, report=args.report,
                report_data=_load_json(args.report.read_bytes()), decision_owner=args.decision_owner,
                tech_lead=args.tech_lead, sme_lead=args.sme_lead, rollback_trigger=args.rollback_trigger,
                rollout_mode=args.rollout_mode,
            )
            encoded = json.dumps(value, indent=2, sort_keys=True) + "\n"
            if args.output is None:
                sys.stdout.write(encoded)
            else:
                args.output.write_text(encoded, encoding="utf-8")
            return 0
        digest = args.artifact_digest
        if digest is not None:
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                raise InputError("--artifact-digest must be sha256:<64 lowercase hex>")
            digest = digest[7:]
        raw = args.manifest.read_bytes()
        failures = manifest.verify(_load_json(raw), args.root, digest, args.model_id)
    except RecursionError:
        print("clearship: input JSON is nested too deeply", file=sys.stderr)
        return 2
    except (OSError, ValueError) as error:
        print(f"clearship: {error}", file=sys.stderr)
        return 2
    result = {"verified": not failures, "failures": failures, "manifest_sha256": hashlib.sha256(raw).hexdigest()}
    sys.stdout.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
    return int(bool(failures))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check agent release evidence.")
    parser.add_argument("--version", action="version", version=f"clearship {__version__}")
    subcommands = parser.add_subparsers(dest="command", required=True)
    check = subcommands.add_parser("check", help="evaluate candidate evidence against a policy")
    check.add_argument("--policy", type=Path, required=True)
    check.add_argument("--evidence", type=Path, required=True)
    check.add_argument("--candidate", required=True, help="expected evaluated revision from CI")
    check.add_argument("--report", type=Path, help="write JSON report, defaults to stdout")
    check.add_argument("--markdown", type=Path, help="also write a Markdown report")
    check.add_argument("--baseline", type=Path, help="last approved JSON report for case-level regression diff")
    check.add_argument("--held-out", type=Path, help="held-out evidence from a protected job (policy.held_out)")
    check.add_argument("--human-baseline", type=Path, help="current process results on the same cases (policy.human_baseline)")
    check.add_argument("--approved-policy", type=Path, help="last approved policy; a loosened policy blocks without approval")
    check.add_argument("--policy-approval", type=Path, help="JSON approval naming approved_by and the policy_sha256 it accepts")
    check.add_argument("--report-only", action="store_true", help="return 0 on a policy block")
    adapt = subcommands.add_parser("adapt", help="convert eval-tool output into schema v2 evidence")
    adapt.add_argument("tool", choices=["promptfoo", "inspect", "deepeval", "langfuse", "rows"])
    adapt.add_argument("--input", type=Path, required=True,
                       help="promptfoo results.json, Inspect JSON log, DeepEval saved test run, Langfuse experiment items, "
                            "or rows as .json array, .jsonl or .csv")
    adapt.add_argument("--candidate", required=True, help="evaluated revision")
    adapt.add_argument("--dataset", required=True, help="dataset identifier, matching the policy")
    adapt.add_argument("--evaluator", required=True, help="evaluator identifier and version")
    adapt.add_argument("--scorer", help="Inspect scorer name when a sample has several")
    adapt.add_argument("--output", type=Path, help="write evidence JSON, defaults to stdout")
    adapt.add_argument("--id-field", help="rows: field holding the stable case ID (dots for nesting)")
    adapt.add_argument("--pass-field", help="rows: boolean pass field")
    adapt.add_argument("--score-field", help="rows: numeric score field, used with --min-score")
    adapt.add_argument("--min-score", help="rows: a score at or above this passes")
    adapt.add_argument("--require", action="append", default=[], metavar="RULE",
                       help="langfuse: score rule, repeatable: NAME (boolean true), NAME>=N, NAME<=N, "
                            "NAME=label[|label], or NAME=@field for the expected label on the item")
    adapt.add_argument("--severity-field", help="rows, langfuse: optional severity field (dots for nesting)")
    adapt.add_argument("--slices-field", help="rows, langfuse: optional slices field (list, or ';'-separated in CSV)")
    adapt.add_argument("--preset", help="rows: field map shipped with Clearship for a named tool; flags override it")
    adapt.add_argument("--mapping", type=Path, help="rows: your own TOML field map (see the template); flags override it")
    doctor = subcommands.add_parser("doctor", help="check the installation and, optionally, your inputs")
    doctor.add_argument("--policy", type=Path)
    doctor.add_argument("--evidence", type=Path)
    doctor.add_argument("--candidate")
    release = subcommands.add_parser("manifest", help="create or verify an immutable release manifest")
    actions = release.add_subparsers(dest="action", required=True)
    create = actions.add_parser("create", help="bind artifact, behavior, policy, evidence and owners")
    target = create.add_mutually_exclusive_group(required=True)
    target.add_argument("--artifact", type=Path, help="deployable file or directory")
    target.add_argument("--artifact-digest", help="sha256:<hex> of an image or package built elsewhere")
    create.add_argument("--behavior", action="append", default=[], metavar="NAME=PATH",
                        help="behavior file or directory, such as prompt=prompts/system.md; repeatable")
    create.add_argument("--model-id", required=True)
    create.add_argument("--policy", type=Path, required=True)
    create.add_argument("--evidence", type=Path, required=True)
    create.add_argument("--report", type=Path, required=True, help="passing JSON report from clearship check")
    create.add_argument("--decision-owner", required=True)
    create.add_argument("--tech-lead", required=True)
    create.add_argument("--sme-lead", required=True)
    create.add_argument("--rollback-trigger", required=True, help="one line, such as 'critical error rate > 1% for 15 min'")
    create.add_argument("--rollout-mode", required=True, choices=manifest.ROLLOUT_MODES)
    create.add_argument("--output", type=Path, help="write manifest JSON, defaults to stdout")
    check_manifest = actions.add_parser("verify", help="recompute every digest and check owners")
    check_manifest.add_argument("--manifest", type=Path, required=True)
    check_manifest.add_argument("--root", type=Path, default=Path("."), help="directory manifest paths are relative to")
    check_manifest.add_argument("--artifact-digest", help="sha256:<hex> of the artifact about to be deployed")
    check_manifest.add_argument("--model-id", required=True, help="model ID the deployment will actually call")
    args = parser.parse_args(argv)
    if args.command == "adapt":
        return _adapt(args)
    if args.command == "doctor":
        return _doctor(args)
    if args.command == "manifest":
        return _manifest(args)
    try:
        inputs = {args.policy.resolve(), args.evidence.resolve()}
        for extra in (args.baseline, args.held_out, args.human_baseline, args.approved_policy, args.policy_approval):
            if extra is not None:
                inputs.add(extra.resolve())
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
        held_out = None
        if args.held_out is not None:
            held_out_bytes = args.held_out.read_bytes()
            held_out = Evidence.parse(_load_json(held_out_bytes))
        human = None
        if args.human_baseline is not None:
            human_bytes = args.human_baseline.read_bytes()
            human = Evidence.parse(_load_json(human_bytes))
        report = evaluate(policy, evidence, args.candidate, held_out, human)
        if human is not None:
            report["human_baseline_evidence_sha256"] = hashlib.sha256(human_bytes).hexdigest()
        if held_out is not None:
            report["held_out_evidence_sha256"] = hashlib.sha256(held_out_bytes).hexdigest()
        if args.policy_approval is not None and args.approved_policy is None:
            raise InputError("--policy-approval requires --approved-policy")
        if args.approved_policy is not None:
            if policy.schema_version != 2:
                raise InputError("--approved-policy requires a schema v2 policy")
            approved_bytes = args.approved_policy.read_bytes()
            approved = Policy.parse(tomllib.loads(approved_bytes.decode("utf-8")))
            loosened = loosenings(approved, policy)
            approved_by = None
            if args.policy_approval is not None:
                approval = _load_json(args.policy_approval.read_bytes())
                if (
                    not isinstance(approval, dict)
                    or approval.keys() != {"schema_version", "policy_sha256", "approved_by"}
                    or type(approval["schema_version"]) is not int
                    or approval["schema_version"] != 1
                    or not isinstance(approval["policy_sha256"], str)
                    or not re.fullmatch(r"[0-9a-f]{64}", approval["policy_sha256"])
                    or not isinstance(approval["approved_by"], str)
                    or not _ID.fullmatch(approval["approved_by"])
                ):
                    raise InputError("policy approval must contain schema_version 1, policy_sha256 and approved_by")
                if approval["policy_sha256"] == hashlib.sha256(policy_bytes).hexdigest():
                    approved_by = approval["approved_by"]
            rule = {"id": "policy_change", "passed": not loosened or approved_by is not None, "case_ids": loosened}
            if approved_by is not None:
                rule["approved_by"] = approved_by
            report["rules"].append(rule)
            if not rule["passed"]:
                report["decision"] = "block"
            report["approved_policy_sha256"] = hashlib.sha256(approved_bytes).hexdigest()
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
