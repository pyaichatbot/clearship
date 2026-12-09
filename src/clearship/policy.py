"""Validate policy and evidence contracts and evaluate immutable snapshots."""

import hashlib
import json
import re
from dataclasses import dataclass
from fractions import Fraction


class InputError(ValueError):
    """An invalid or incompatible policy or evidence bundle."""


_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:/@+-]{0,255}", re.ASCII)
_SHA256 = re.compile(r"[0-9a-f]{64}", re.ASCII)


def _identifier(value, field):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise InputError(f"{field} must be a valid identifier")
    return value


def _fields(value, expected, field):
    if not isinstance(value, dict) or value.keys() != expected:
        raise InputError(f"{field} must contain exactly: {', '.join(sorted(expected))}")


def _version(value, field):
    if type(value) is not int or value not in (1, 2):
        raise InputError(f"{field} must use schema_version 1 or 2")


def _percentage(value, field):
    if type(value) is not int or not 0 <= value <= 100:
        raise InputError(f"{field} must be an integer from 0 to 100")


def _digest(ids):
    payload = json.dumps(sorted(ids), ensure_ascii=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class Policy:
    dataset: str
    min_cases: int
    min_pass_percent: int
    critical_cases: frozenset[str]
    schema_version: int = 1
    min_trials: int = 1
    locked_case_ids: frozenset[str] | None = None
    case_manifest_sha256: str | None = None
    severity: dict | None = None
    slices: dict | None = None

    @classmethod
    def parse(cls, value):
        if not isinstance(value, dict):
            raise InputError("policy must be an object")
        version = value.get("schema_version")
        _version(version, "policy")
        base = {"schema_version", "dataset", "min_cases", "min_pass_percent", "critical_cases"}
        extras = {"min_trials", "case_ids", "case_manifest_sha256", "severity", "slices"}
        if version == 1:
            _fields(value, base, "policy")
        elif value.keys() - base - extras or base - value.keys():
            raise InputError(
                f"policy must contain {', '.join(sorted(base))} and may contain {', '.join(sorted(extras))}"
            )
        dataset = _identifier(value["dataset"], "policy.dataset")
        minimum = value["min_cases"]
        percentage = value["min_pass_percent"]
        if type(minimum) is not int or minimum < 1:
            raise InputError("policy.min_cases must be a positive integer")
        _percentage(percentage, "policy.min_pass_percent")
        critical = value["critical_cases"]
        if not isinstance(critical, list):
            raise InputError("policy.critical_cases must be an array")
        critical_ids = frozenset(_identifier(case, "critical case") for case in critical)
        if len(critical_ids) != len(critical):
            raise InputError("policy.critical_cases contains duplicate IDs")
        if version == 1:
            return cls(dataset, minimum, percentage, critical_ids)

        min_trials = value.get("min_trials", 1)
        if type(min_trials) is not int or min_trials < 1:
            raise InputError("policy.min_trials must be a positive integer")
        case_ids = value.get("case_ids")
        locked_ids = None
        if case_ids is not None:
            if not isinstance(case_ids, list):
                raise InputError("policy.case_ids must be an array")
            locked_ids = frozenset(_identifier(case, "policy.case_ids") for case in case_ids)
            if len(locked_ids) != len(case_ids):
                raise InputError("policy.case_ids contains duplicate IDs")
            outside = sorted(critical_ids - locked_ids)
            if outside:
                raise InputError(f"policy.critical_cases are not in policy.case_ids: {', '.join(outside)}")
        manifest = value.get("case_manifest_sha256")
        if manifest is not None and (not isinstance(manifest, str) or not _SHA256.fullmatch(manifest)):
            raise InputError("policy.case_manifest_sha256 must be a lowercase SHA-256 digest")
        if locked_ids is not None:
            derived = _digest(locked_ids)
            if manifest is not None and manifest != derived:
                raise InputError("policy case manifest digest does not match policy.case_ids")
            manifest = derived
        severity = value.get("severity", {})
        if not isinstance(severity, dict):
            raise InputError("policy.severity must be a table")
        parsed_severity = {}
        for name, config in severity.items():
            _identifier(name, "severity tier")
            if not isinstance(config, dict) or config.keys() - {"weight", "min_pass_percent"}:
                raise InputError(f"policy.severity.{name} has invalid fields")
            weight = config.get("weight", 1)
            if type(weight) is not int or weight < 1:
                raise InputError(f"policy.severity.{name}.weight must be a positive integer")
            threshold = config.get("min_pass_percent")
            if threshold is not None:
                _percentage(threshold, f"policy.severity.{name}.min_pass_percent")
            parsed_severity[name] = {"weight": weight, "min_pass_percent": threshold}
        slices = value.get("slices", {})
        if not isinstance(slices, dict):
            raise InputError("policy.slices must be a table")
        parsed_slices = {}
        for name, config in slices.items():
            _identifier(name, "slice name")
            if not isinstance(config, dict) or config.keys() - {"min_cases", "min_pass_percent"}:
                raise InputError(f"policy.slices.{name} has invalid fields")
            count = config.get("min_cases", 1)
            threshold = config.get("min_pass_percent", percentage)
            if type(count) is not int or count < 1:
                raise InputError(f"policy.slices.{name}.min_cases must be a positive integer")
            _percentage(threshold, f"policy.slices.{name}.min_pass_percent")
            parsed_slices[name] = {"min_cases": count, "min_pass_percent": threshold}
        return cls(dataset, minimum, percentage, critical_ids, 2, min_trials, locked_ids, manifest, parsed_severity, parsed_slices)


@dataclass(frozen=True)
class Case:
    passed: bool
    trials: tuple[bool, ...]
    severity: str | None = None
    slices: tuple[str, ...] = ()
    metadata: dict | None = None


@dataclass(frozen=True)
class Evidence:
    candidate: str
    dataset: str
    evaluator: str
    cases: dict[str, Case]
    schema_version: int = 1
    case_manifest_sha256: str | None = None

    @classmethod
    def parse(cls, value):
        base = {"schema_version", "candidate", "dataset", "evaluator", "cases"}
        version = value.get("schema_version") if isinstance(value, dict) else None
        if type(version) is int and version == 2:
            if value.keys() - base - {"case_manifest_sha256"} or base - value.keys():
                raise InputError(
                    f"evidence must contain {', '.join(sorted(base))} and may contain case_manifest_sha256"
                )
        else:
            _fields(value, base, "evidence")
            _version(version, "evidence")
        candidate = _identifier(value["candidate"], "evidence.candidate")
        dataset = _identifier(value["dataset"], "evidence.dataset")
        evaluator = _identifier(value["evaluator"], "evidence.evaluator")
        if version == 2:
            manifest = value.get("case_manifest_sha256")
            if manifest is not None and (not isinstance(manifest, str) or not _SHA256.fullmatch(manifest)):
                raise InputError("evidence.case_manifest_sha256 must be a lowercase SHA-256 digest")
        else:
            manifest = None
        if not isinstance(value["cases"], list):
            raise InputError("evidence.cases must be an array")
        results = {}
        for item in value["cases"]:
            if version == 1:
                _fields(item, {"id", "passed"}, "case")
            else:
                if not isinstance(item, dict) or item.keys() - {"id", "trials", "severity", "slices", "metadata"} or not {"id", "trials"} <= item.keys():
                    raise InputError("case must contain id and trials and only known v2 fields")
            case_id = _identifier(item["id"], "case.id")
            if case_id in results:
                raise InputError(f"duplicate case ID: {case_id}")
            if version == 1:
                if type(item["passed"]) is not bool:
                    raise InputError(f"case {case_id} requires a boolean passed value")
                results[case_id] = Case(item["passed"], (item["passed"],))
                continue
            trials = item["trials"]
            if not isinstance(trials, list) or not trials or any(type(result) is not bool for result in trials):
                raise InputError(f"case {case_id}.trials must be a non-empty array of booleans")
            severity = item.get("severity")
            if severity is not None:
                severity = _identifier(severity, f"case {case_id}.severity")
            slices = item.get("slices", [])
            if not isinstance(slices, list):
                raise InputError(f"case {case_id}.slices must be an array")
            parsed_slices = tuple(_identifier(name, f"case {case_id}.slice") for name in slices)
            if len(set(parsed_slices)) != len(parsed_slices):
                raise InputError(f"case {case_id}.slices contains duplicates")
            metadata = item.get("metadata")
            if metadata is not None and not isinstance(metadata, dict):
                raise InputError(f"case {case_id}.metadata must be an object")
            results[case_id] = Case(all(trials), tuple(trials), severity, parsed_slices, metadata)
        return cls(candidate, dataset, evaluator, results, version, manifest)


def evaluate(policy: Policy, evidence: Evidence, expected_candidate: str) -> dict:
    """Return deterministic rule-level results with exact threshold comparisons."""
    _identifier(expected_candidate, "expected candidate")
    if evidence.candidate != expected_candidate:
        raise InputError("evidence candidate does not match the expected revision")
    if evidence.dataset != policy.dataset:
        raise InputError("evidence dataset does not match the release policy")
    if policy.schema_version == 2 and evidence.schema_version != 2:
        raise InputError("schema v2 policy requires schema v2 evidence")
    if evidence.schema_version == 2 and evidence.case_manifest_sha256 is not None:
        if evidence.case_manifest_sha256 != _digest(evidence.cases):
            raise InputError("evidence case manifest digest does not match observed case IDs")

    total = len(evidence.cases)
    passed = sum(case.passed for case in evidence.cases.values())
    missing = sorted(policy.critical_cases - evidence.cases.keys())
    failed = sorted(case for case in policy.critical_cases if case in evidence.cases and not evidence.cases[case].passed)
    if policy.schema_version == 1:
        pass_percent = Fraction(passed * 100, total) if total else Fraction(0)
        rules = [
            {"id": "minimum_cases", "passed": total >= policy.min_cases, "actual": total, "required": policy.min_cases},
            {"id": "minimum_pass_percent", "passed": bool(total) and pass_percent >= policy.min_pass_percent, "actual": round(float(pass_percent), 4) if total else None, "required": policy.min_pass_percent},
            {"id": "critical_coverage", "passed": not missing, "case_ids": missing},
            {"id": "critical_failures", "passed": not failed, "case_ids": failed},
        ]
    else:
        rules = [{"id": "minimum_cases", "passed": total >= policy.min_cases, "actual": total, "required": policy.min_cases}]
        if policy.min_trials > 1:
            short = sorted(case_id for case_id, case in evidence.cases.items() if len(case.trials) < policy.min_trials)
            rules.append({"id": "minimum_trials", "passed": not short, "case_ids": short, "required": policy.min_trials})
        weights = {}
        for case_id, case in evidence.cases.items():
            if policy.severity and (case.severity not in policy.severity):
                raise InputError(f"case {case_id} has missing or unconfigured severity")
            weights[case_id] = policy.severity.get(case.severity, {"weight": 1})["weight"] if policy.severity else 1
        weighted_total = sum(weights.values())
        weighted_passed = sum(weight for case_id, weight in weights.items() if evidence.cases[case_id].passed)
        percent = Fraction(weighted_passed * 100, weighted_total) if weighted_total else Fraction(0)
        rules.append({"id": "weighted_pass_percent", "passed": bool(total) and percent >= policy.min_pass_percent, "actual": round(float(percent), 4) if total else None, "required": policy.min_pass_percent})
        for tier, config in (policy.severity or {}).items():
            threshold = config["min_pass_percent"]
            if threshold is None:
                continue
            ids = [case_id for case_id, case in evidence.cases.items() if case.severity == tier]
            if not ids:
                continue  # a tier with no cases has nothing to measure; coverage belongs to case_ids
            numerator = sum(weights[case_id] for case_id in ids if evidence.cases[case_id].passed)
            denominator = sum(weights[case_id] for case_id in ids)
            tier_percent = Fraction(numerator * 100, denominator) if denominator else Fraction(0)
            rules.append({"id": f"severity:{tier}", "passed": tier_percent >= threshold, "actual": round(float(tier_percent), 4), "required": threshold, "case_ids": sorted(case_id for case_id in ids if not evidence.cases[case_id].passed)})
        rules.extend([{"id": "critical_coverage", "passed": not missing, "case_ids": missing}, {"id": "critical_failures", "passed": not failed, "case_ids": failed}])
        flaky = sorted(case_id for case_id, case in evidence.cases.items() if len(set(case.trials)) > 1)
        rules.append({"id": "critical_flaky", "passed": not any(case_id in policy.critical_cases for case_id in flaky), "case_ids": sorted(set(flaky) & policy.critical_cases)})
        actual_digest = _digest(evidence.cases)
        if policy.locked_case_ids is not None or policy.case_manifest_sha256 is not None:
            mismatch = policy.locked_case_ids is not None and set(evidence.cases) != policy.locked_case_ids
            digest_mismatch = policy.case_manifest_sha256 is not None and actual_digest != policy.case_manifest_sha256
            rules.append({"id": "locked_case_manifest", "passed": not (mismatch or digest_mismatch), "expected_sha256": policy.case_manifest_sha256, "actual_sha256": actual_digest, "missing_case_ids": sorted((policy.locked_case_ids or set()) - evidence.cases.keys()), "unexpected_case_ids": sorted(evidence.cases.keys() - (policy.locked_case_ids or evidence.cases.keys()))})
        for slice_name, config in (policy.slices or {}).items():
            ids = [case_id for case_id, case in evidence.cases.items() if slice_name in case.slices]
            slice_pass = sum(evidence.cases[case_id].passed for case_id in ids)
            slice_pct = Fraction(slice_pass * 100, len(ids)) if ids else Fraction(0)
            rules.append({"id": f"slice:{slice_name}", "passed": len(ids) >= config["min_cases"] and bool(ids) and slice_pct >= config["min_pass_percent"], "actual": round(float(slice_pct), 4) if ids else None, "required": config["min_pass_percent"], "total_cases": len(ids), "min_cases": config["min_cases"], "failed_case_ids": sorted(case_id for case_id in ids if not evidence.cases[case_id].passed)})

    result = {
        "schema_version": 2 if 2 in (policy.schema_version, evidence.schema_version) else 1, "decision": "pass" if all(rule["passed"] for rule in rules) else "block",
        "candidate": evidence.candidate, "dataset": evidence.dataset, "evaluator": evidence.evaluator,
        "total_cases": total, "passed_cases": passed, "rules": rules,
        "failed_case_ids": sorted(case_id for case_id, case in evidence.cases.items() if not case.passed),
    }
    if evidence.schema_version == 2:
        result["evidence_schema_version"] = 2
        result["flaky_case_ids"] = sorted(case_id for case_id, case in evidence.cases.items() if len(set(case.trials)) > 1)
        result["metadata"] = {case_id: case.metadata for case_id, case in evidence.cases.items() if case.metadata is not None}
        result["case_manifest_sha256"] = _digest(evidence.cases)
        result["case_ids"] = sorted(evidence.cases)
    return result
