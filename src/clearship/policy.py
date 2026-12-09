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
STAGES = ("offline", "shadow")
SOURCES = ("production-snapshot", "shadow", "historical", "synthetic")
_PRODUCTION = {"production-snapshot", "shadow"}
BUDGETS = {"p95_latency_ms": "latency_ms", "cost_per_case_usd": "cost_usd"}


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


def _weighting(section, field, severity):
    value = section.get("weighting")
    if value is None:
        return None
    if value != "severity":
        raise InputError(f'policy.{field}.weighting must be "severity" (omit it to count each case once)')
    if not severity:
        raise InputError(f'policy.{field}.weighting = "severity" needs tiers in policy.severity')
    return value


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
    held_out: dict | None = None
    required_stage: str | None = None
    min_production_share_percent: int | None = None
    budgets: dict | None = None
    human_baseline: dict | None = None
    default_severity: str | None = None
    case_content_sha256: str | None = None

    @classmethod
    def parse(cls, value):
        if not isinstance(value, dict):
            raise InputError("policy must be an object")
        version = value.get("schema_version")
        _version(version, "policy")
        base = {"schema_version", "dataset", "min_cases", "min_pass_percent", "critical_cases"}
        extras = {"min_trials", "case_ids", "case_manifest_sha256", "case_content_sha256", "severity", "slices", "held_out",
                  "required_stage", "min_production_share_percent", "budgets", "human_baseline", "default_severity"}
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
        content = value.get("case_content_sha256")
        if content is not None and (not isinstance(content, str) or not _SHA256.fullmatch(content)):
            raise InputError("policy.case_content_sha256 must be a lowercase SHA-256 digest")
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
        default_severity = value.get("default_severity")
        if default_severity is not None and default_severity not in parsed_severity:
            raise InputError("policy.default_severity must name a tier in policy.severity")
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
        held_out = value.get("held_out")
        if held_out is not None:
            known = {"dataset", "min_pass_percent", "min_cases", "evaluator", "max_gap_percent", "weighting"}
            if not isinstance(held_out, dict) or held_out.keys() - known or not {"dataset", "min_pass_percent"} <= held_out.keys():
                raise InputError("policy.held_out must contain dataset and min_pass_percent and may contain min_cases, evaluator, max_gap_percent, weighting")
            _identifier(held_out["dataset"], "policy.held_out.dataset")
            if held_out["dataset"] == dataset:
                raise InputError("policy.held_out.dataset must differ from policy.dataset")
            _percentage(held_out["min_pass_percent"], "policy.held_out.min_pass_percent")
            count = held_out.get("min_cases", 1)
            if type(count) is not int or count < 1:
                raise InputError("policy.held_out.min_cases must be a positive integer")
            if "evaluator" in held_out:
                _identifier(held_out["evaluator"], "policy.held_out.evaluator")
            if "max_gap_percent" in held_out:
                _percentage(held_out["max_gap_percent"], "policy.held_out.max_gap_percent")
            held_out = {
                "dataset": held_out["dataset"], "min_pass_percent": held_out["min_pass_percent"], "min_cases": count,
                "evaluator": held_out.get("evaluator"), "max_gap_percent": held_out.get("max_gap_percent"),
                "weighting": _weighting(held_out, "held_out", parsed_severity),
            }
        stage = value.get("required_stage")
        if stage is not None and stage not in STAGES:
            raise InputError(f"policy.required_stage must be one of {', '.join(STAGES)}")
        share = value.get("min_production_share_percent")
        if share is not None:
            _percentage(share, "policy.min_production_share_percent")
        human = value.get("human_baseline")
        if human is not None:
            if not isinstance(human, dict) or human.keys() - {"evaluator", "max_drop_percent", "min_shared_cases", "weighting"}:
                raise InputError("policy.human_baseline may contain evaluator, max_drop_percent, min_shared_cases, weighting")
            if "evaluator" in human:
                _identifier(human["evaluator"], "policy.human_baseline.evaluator")
            drop = human.get("max_drop_percent", 0)
            _percentage(drop, "policy.human_baseline.max_drop_percent")
            shared = human.get("min_shared_cases", 1)
            if type(shared) is not int or shared < 1:
                raise InputError("policy.human_baseline.min_shared_cases must be a positive integer")
            human = {"evaluator": human.get("evaluator"), "max_drop_percent": drop, "min_shared_cases": shared,
                     "weighting": _weighting(human, "human_baseline", parsed_severity)}
        budgets = value.get("budgets")
        if budgets is not None:
            if not isinstance(budgets, dict):
                raise InputError("policy.budgets must be a table")
            budgets = dict(budgets)
            coverage = budgets.pop("min_coverage", 1)
            if type(coverage) not in (int, float) or not 0 <= coverage <= 1:
                raise InputError("policy.budgets.min_coverage must be a number from 0 to 1")
            coverage = Fraction(str(coverage))
            if not budgets or budgets.keys() - BUDGETS.keys():
                raise InputError(f"policy.budgets may contain only {', '.join(sorted(BUDGETS))} and min_coverage")
            for name, limit in budgets.items():
                if type(limit) not in (int, float) or not limit >= 0 or limit == float("inf"):
                    raise InputError(f"policy.budgets.{name} must be a finite non-negative number")
            budgets = {name: Fraction(str(limit)) for name, limit in budgets.items()}
            if coverage < 1:
                budgets["min_coverage"] = coverage
        return cls(dataset, minimum, percentage, critical_ids, 2, min_trials, locked_ids, manifest, parsed_severity,
                   parsed_slices, held_out, stage, share, budgets, human, default_severity, content)


@dataclass(frozen=True)
class Case:
    passed: bool
    trials: tuple[bool, ...]
    severity: str | None = None
    slices: tuple[str, ...] = ()
    metadata: dict | None = None
    source: str | None = None
    metrics: dict | None = None


@dataclass(frozen=True)
class Evidence:
    candidate: str
    dataset: str
    evaluator: str
    cases: dict[str, Case]
    schema_version: int = 1
    case_manifest_sha256: str | None = None
    stage: str | None = None

    @classmethod
    def parse(cls, value):
        base = {"schema_version", "candidate", "dataset", "evaluator", "cases"}
        version = value.get("schema_version") if isinstance(value, dict) else None
        if type(version) is int and version == 2:
            if value.keys() - base - {"case_manifest_sha256", "stage"} or base - value.keys():
                raise InputError(
                    f"evidence must contain {', '.join(sorted(base))} and may contain case_manifest_sha256, stage"
                )
            if "stage" in value and value["stage"] not in STAGES:
                raise InputError(f"evidence.stage must be one of {', '.join(STAGES)}")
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
                if not isinstance(item, dict) or item.keys() - {"id", "trials", "severity", "slices", "metadata", "source", "metrics"} or not {"id", "trials"} <= item.keys():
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
            source = item.get("source")
            if source is not None and source not in SOURCES:
                raise InputError(f"case {case_id}.source must be one of {', '.join(SOURCES)}")
            metrics = item.get("metrics")
            if metrics is not None:
                if not isinstance(metrics, dict) or metrics.keys() - set(BUDGETS.values()):
                    raise InputError(f"case {case_id}.metrics may contain only {', '.join(sorted(BUDGETS.values()))}")
                for name, number in metrics.items():
                    if type(number) not in (int, float) or not number >= 0 or number == float("inf"):
                        raise InputError(f"case {case_id}.metrics.{name} must be a finite non-negative number")
                metrics = {name: Fraction(str(number)) for name, number in metrics.items()}
            results[case_id] = Case(all(trials), tuple(trials), severity, parsed_slices, metadata, source, metrics)
        stage = value.get("stage") if version == 2 else None
        return cls(candidate, dataset, evaluator, results, version, manifest, stage)


def loosenings(approved: Policy, candidate: Policy) -> list[str]:
    """List every policy change that is not provably as strict as the approved policy."""
    found = []
    if candidate.schema_version < approved.schema_version:
        found.append("schema_version")
    approved_lock = (approved.locked_case_ids, approved.case_manifest_sha256)
    # A rename is not looser only when the same case list and the same case contents are pinned in both policies.
    same_cases = approved_lock != (None, None) and approved_lock == (candidate.locked_case_ids, candidate.case_manifest_sha256)
    same_content = approved.case_content_sha256 is not None and approved.case_content_sha256 == candidate.case_content_sha256
    if candidate.dataset != approved.dataset and not (same_cases and same_content):
        found.append("dataset")
    if approved.case_content_sha256 is not None and candidate.case_content_sha256 != approved.case_content_sha256:
        found.append("case_content_sha256")
    if candidate.min_cases < approved.min_cases:
        found.append("min_cases")
    if candidate.min_pass_percent < approved.min_pass_percent:
        found.append("min_pass_percent")
    found.extend(f"critical_cases:{case}" for case in sorted(approved.critical_cases - candidate.critical_cases))
    if candidate.min_trials < approved.min_trials:
        found.append("min_trials")
    if approved_lock != (None, None) and approved_lock != (candidate.locked_case_ids, candidate.case_manifest_sha256):
        found.append("case_ids")
    old_tiers, new_tiers = approved.severity or {}, candidate.severity or {}
    for tier in sorted(old_tiers.keys() | new_tiers.keys()):
        old, new = old_tiers.get(tier), new_tiers.get(tier)
        # Any weight change or added/removed tier reweights the aggregate, so it needs approval.
        if old is None or new is None or old["weight"] != new["weight"] or (
            old["min_pass_percent"] is not None
            and (new["min_pass_percent"] is None or new["min_pass_percent"] < old["min_pass_percent"])
        ):
            found.append(f"severity:{tier}")
    if candidate.default_severity != approved.default_severity:
        found.append("default_severity")
    for name, old in sorted((approved.slices or {}).items()):
        new = (candidate.slices or {}).get(name)
        if new is None or new["min_cases"] < old["min_cases"] or new["min_pass_percent"] < old["min_pass_percent"]:
            found.append(f"slices:{name}")
    old, new = approved.held_out, candidate.held_out
    if old is not None and (
        new is None
        or (new["dataset"], new["evaluator"]) != (old["dataset"], old["evaluator"])
        or new["min_cases"] < old["min_cases"]
        or new["min_pass_percent"] < old["min_pass_percent"]
        or new["weighting"] != old["weighting"]
        or old["max_gap_percent"] is not None
        and (new["max_gap_percent"] is None or new["max_gap_percent"] > old["max_gap_percent"])
    ):
        found.append("held_out")
    if approved.required_stage is not None and candidate.required_stage != approved.required_stage:
        found.append("required_stage")
    old_share, new_share = approved.min_production_share_percent, candidate.min_production_share_percent
    if old_share is not None and (new_share is None or new_share < old_share):
        found.append("min_production_share_percent")
    old, new = approved.human_baseline, candidate.human_baseline
    if old is not None and (
        new is None or new["evaluator"] != old["evaluator"] or new["weighting"] != old["weighting"]
        or new["max_drop_percent"] > old["max_drop_percent"] or new["min_shared_cases"] < old["min_shared_cases"]
    ):
        found.append("human_baseline")
    for name, limit in sorted((approved.budgets or {}).items()):
        if name in BUDGETS:
            new_limit = (candidate.budgets or {}).get(name)
            if new_limit is None or new_limit > limit:
                found.append(f"budgets:{name}")
    if (candidate.budgets or {}).get("min_coverage", 1) < (approved.budgets or {}).get("min_coverage", 1):
        found.append("budgets:min_coverage")
    return found


def _pass_percent(evidence):
    total = len(evidence.cases)
    return Fraction(sum(case.passed for case in evidence.cases.values()) * 100, total) if total else Fraction(0)


def _tiers(policy, evidence, label):
    """Severity tier of every case; weighting by severity needs one on every case."""
    tiers = {}
    for case_id, case in evidence.cases.items():
        tiers[case_id] = case.severity if case.severity is not None else policy.default_severity
        if tiers[case_id] not in policy.severity:
            raise InputError(
                f'{label} case {case_id} has missing or unconfigured severity; weighting = "severity" needs a '
                "configured tier on every case in both suites, or policy.default_severity"
            )
    return tiers


def _weighted_percent(policy, evidence, ids, tiers):
    total = sum(policy.severity[tiers[case_id]]["weight"] for case_id in ids)
    passed = sum(policy.severity[tiers[case_id]]["weight"] for case_id in ids if evidence.cases[case_id].passed)
    return Fraction(passed * 100, total) if total else Fraction(0)


def evaluate(policy: Policy, evidence: Evidence, expected_candidate: str, held_out: Evidence | None = None,
             human: Evidence | None = None) -> dict:
    """Return deterministic rule-level results with exact threshold comparisons."""
    _identifier(expected_candidate, "expected candidate")
    if (policy.human_baseline is None) != (human is None):
        raise InputError(
            "policy.human_baseline requires human baseline evidence" if human is None
            else "human baseline evidence requires policy.human_baseline"
        )
    if human is not None:
        if human.dataset != policy.dataset:
            raise InputError("human baseline evidence must use the policy dataset, graded on the same rubric")
        if policy.human_baseline["evaluator"] is not None and human.evaluator != policy.human_baseline["evaluator"]:
            raise InputError("human baseline evidence evaluator does not match policy.human_baseline.evaluator")
    if (policy.held_out is None) != (held_out is None):
        raise InputError(
            "policy.held_out requires held-out evidence" if held_out is None
            else "held-out evidence requires policy.held_out"
        )
    if held_out is not None:
        if held_out.candidate != expected_candidate:
            raise InputError("held-out evidence candidate does not match the expected revision")
        if held_out.dataset != policy.held_out["dataset"]:
            raise InputError("held-out evidence dataset does not match policy.held_out.dataset")
        if policy.held_out["evaluator"] is not None and held_out.evaluator != policy.held_out["evaluator"]:
            raise InputError("held-out evidence evaluator does not match policy.held_out.evaluator")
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
        weights, tiers = {}, {}
        for case_id, case in evidence.cases.items():
            # A case without severity takes default_severity; an unknown tier is still an error.
            tiers[case_id] = case.severity if case.severity is not None else policy.default_severity
            if policy.severity and (tiers[case_id] not in policy.severity):
                raise InputError(f"case {case_id} has missing or unconfigured severity")
            weights[case_id] = policy.severity.get(tiers[case_id], {"weight": 1})["weight"] if policy.severity else 1
        weighted_total = sum(weights.values())
        weighted_passed = sum(weight for case_id, weight in weights.items() if evidence.cases[case_id].passed)
        percent = Fraction(weighted_passed * 100, weighted_total) if weighted_total else Fraction(0)
        rules.append({"id": "weighted_pass_percent", "passed": bool(total) and percent >= policy.min_pass_percent, "actual": round(float(percent), 4) if total else None, "required": policy.min_pass_percent})
        for tier, config in (policy.severity or {}).items():
            threshold = config["min_pass_percent"]
            if threshold is None:
                continue
            ids = [case_id for case_id in evidence.cases if tiers[case_id] == tier]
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

    if policy.required_stage is not None:
        rules.append({"id": "required_stage", "passed": evidence.stage == policy.required_stage, "actual": evidence.stage, "required": policy.required_stage})
    if policy.min_production_share_percent is not None:
        production = sum(case.source in _PRODUCTION for case in evidence.cases.values())
        share = Fraction(production * 100, total) if total else Fraction(0)
        rules.append({"id": "production_share_percent", "passed": bool(total) and share >= policy.min_production_share_percent, "actual": round(float(share), 4) if total else None, "required": policy.min_production_share_percent})
    coverage = (policy.budgets or {}).get("min_coverage", 1)
    for name, limit in sorted((policy.budgets or {}).items()):
        if name not in BUDGETS:
            continue
        metric = BUDGETS[name]
        missing_metric = sorted(case_id for case_id, case in evidence.cases.items() if metric not in (case.metrics or {}))
        measured = total - len(missing_metric)
        if missing_metric and (not measured or Fraction(measured, total) < coverage):
            needed = "on every case" if coverage == 1 else f"on at least {float(coverage):g} of cases (budgets.min_coverage)"
            raise InputError(
                f"policy.budgets.{name} needs metrics.{metric} {needed}; {len(missing_metric)} of {total} "
                f"cases lack it, e.g. {', '.join(missing_metric[:5])}. Record it, lower budgets.min_coverage, "
                "or remove the budget."
            )
        values = sorted(case.metrics[metric] for case in evidence.cases.values() if metric in (case.metrics or {}))
        if name == "p95_latency_ms":
            actual = values[max(0, -(-95 * len(values) // 100) - 1)] if values else None  # nearest-rank p95
        else:
            actual = sum(values) / len(values) if values else None
        rule = {"id": f"budget:{name}", "passed": actual is not None and actual <= limit, "actual": round(float(actual), 4) if actual is not None else None, "required": float(limit) if limit.denominator != 1 else int(limit)}
        if missing_metric:
            rule["measured_cases"] = measured  # present only when some cases lack the metric
        rules.append(rule)
    if human is not None:
        config = policy.human_baseline
        shared = sorted(human.cases.keys() & evidence.cases.keys())
        if config["weighting"] is not None:
            agent_tiers, human_tiers = _tiers(policy, evidence, "evidence"), _tiers(policy, human, "human baseline")
            differ = [case_id for case_id in shared if agent_tiers[case_id] != human_tiers[case_id]]
            if differ:
                raise InputError(f"human baseline severity differs from the evidence for: {', '.join(differ[:5])}")
        if shared and config["weighting"] is not None:
            agent = _weighted_percent(policy, evidence, shared, agent_tiers)
            people = _weighted_percent(policy, human, shared, agent_tiers)
        elif shared:
            agent = Fraction(sum(evidence.cases[case_id].passed for case_id in shared) * 100, len(shared))
            people = Fraction(sum(human.cases[case_id].passed for case_id in shared) * 100, len(shared))
        if shared:
            required = max(people - config["max_drop_percent"], Fraction(0))
        rules.append({
            "id": "human_baseline",
            "passed": len(shared) >= config["min_shared_cases"] and agent >= required,
            "actual": round(float(agent), 4) if shared else None,
            "required": round(float(required), 4) if shared else None,
            # cases the current process gets right and the candidate gets wrong
            "case_ids": [case_id for case_id in shared if human.cases[case_id].passed and not evidence.cases[case_id].passed],
        })
    if held_out is not None:
        config = policy.held_out
        held_percent, dev_percent = _pass_percent(held_out), _pass_percent(evidence)
        if config["weighting"] is not None:  # both sides of the gap use the same weighting
            dev_tiers, held_tiers = _tiers(policy, evidence, "evidence"), _tiers(policy, held_out, "held-out")
            held_percent = _weighted_percent(policy, held_out, held_out.cases, held_tiers)
            dev_percent = _weighted_percent(policy, evidence, evidence.cases, dev_tiers)
        overlap = sorted(held_out.cases.keys() & evidence.cases.keys())
        rules.extend([
            {"id": "held_out_minimum_cases", "passed": len(held_out.cases) >= config["min_cases"], "actual": len(held_out.cases), "required": config["min_cases"]},
            {"id": "held_out_pass_percent", "passed": bool(held_out.cases) and held_percent >= config["min_pass_percent"], "actual": round(float(held_percent), 4) if held_out.cases else None, "required": config["min_pass_percent"]},
            {"id": "held_out_disjoint", "passed": not overlap, "case_ids": overlap},
        ])
        gap = dev_percent - held_percent
        held_out_summary = {
            "dataset": held_out.dataset, "evaluator": held_out.evaluator,
            "total_cases": len(held_out.cases), "passed_cases": sum(case.passed for case in held_out.cases.values()),
            "gap_percent": round(float(gap), 4), "max_gap_percent": config["max_gap_percent"],
            "gap_warning": config["max_gap_percent"] is not None and gap > config["max_gap_percent"],
        }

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
    if held_out is not None:
        result["held_out"] = held_out_summary
    return result
