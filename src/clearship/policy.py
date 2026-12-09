"""Validate the v1 input contracts and evaluate an immutable snapshot."""

import re
from dataclasses import dataclass
from fractions import Fraction


class InputError(ValueError):
    """An invalid or incompatible policy or evidence bundle."""


_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:/@+-]{0,255}", re.ASCII)


def _identifier(value, field):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise InputError(f"{field} must be a valid identifier")
    return value


def _fields(value, expected, field):
    if not isinstance(value, dict) or value.keys() != expected:
        raise InputError(f"{field} must contain exactly: {', '.join(sorted(expected))}")


def _version(value, field):
    if type(value) is not int or value != 1:
        raise InputError(f"{field} must use schema_version 1")


@dataclass(frozen=True)
class Policy:
    dataset: str
    min_cases: int
    min_pass_percent: int
    critical_cases: frozenset[str]

    @classmethod
    def parse(cls, value):
        _fields(
            value,
            {"schema_version", "dataset", "min_cases", "min_pass_percent", "critical_cases"},
            "policy",
        )
        _version(value["schema_version"], "policy")
        dataset = _identifier(value["dataset"], "policy.dataset")
        minimum = value["min_cases"]
        percentage = value["min_pass_percent"]
        if type(minimum) is not int or minimum < 1:
            raise InputError("policy.min_cases must be a positive integer")
        if type(percentage) is not int or not 0 <= percentage <= 100:
            raise InputError("policy.min_pass_percent must be an integer from 0 to 100")
        critical = value["critical_cases"]
        if not isinstance(critical, list):
            raise InputError("policy.critical_cases must be an array")
        critical_ids = frozenset(_identifier(case, "critical case") for case in critical)
        if len(critical_ids) != len(critical):
            raise InputError("policy.critical_cases contains duplicate IDs")
        return cls(dataset, minimum, percentage, critical_ids)


@dataclass(frozen=True)
class Evidence:
    candidate: str
    dataset: str
    evaluator: str
    cases: dict[str, bool]

    @classmethod
    def parse(cls, value):
        _fields(value, {"schema_version", "candidate", "dataset", "evaluator", "cases"}, "evidence")
        _version(value["schema_version"], "evidence")
        candidate = _identifier(value["candidate"], "evidence.candidate")
        dataset = _identifier(value["dataset"], "evidence.dataset")
        evaluator = _identifier(value["evaluator"], "evidence.evaluator")
        if not isinstance(value["cases"], list):
            raise InputError("evidence.cases must be an array")
        results = {}
        for case in value["cases"]:
            _fields(case, {"id", "passed"}, "case")
            case_id = _identifier(case["id"], "case.id")
            if case_id in results:
                raise InputError(f"duplicate case ID: {case_id}")
            if type(case["passed"]) is not bool:
                raise InputError(f"case {case_id} requires a boolean passed value")
            results[case_id] = case["passed"]
        return cls(candidate, dataset, evaluator, results)


def evaluate(policy: Policy, evidence: Evidence, expected_candidate: str) -> dict:
    """Return rule-level results with exact threshold comparisons."""
    _identifier(expected_candidate, "expected candidate")
    if evidence.candidate != expected_candidate:
        raise InputError("evidence candidate does not match the expected revision")
    if evidence.dataset != policy.dataset:
        raise InputError("evidence dataset does not match the release policy")

    total = len(evidence.cases)
    passed = sum(evidence.cases.values())
    pass_percent = Fraction(passed * 100, total) if total else Fraction(0)
    missing = sorted(policy.critical_cases - evidence.cases.keys())
    failed = sorted(case for case in policy.critical_cases if evidence.cases.get(case) is False)
    rules = [
        {
            "id": "minimum_cases",
            "passed": total >= policy.min_cases,
            "actual": total,
            "required": policy.min_cases,
        },
        {
            "id": "minimum_pass_percent",
            "passed": bool(total) and pass_percent >= policy.min_pass_percent,
            "actual": round(float(pass_percent), 4) if total else None,
            "required": policy.min_pass_percent,
        },
        {"id": "critical_coverage", "passed": not missing, "case_ids": missing},
        {"id": "critical_failures", "passed": not failed, "case_ids": failed},
    ]
    return {
        "schema_version": 1,
        "decision": "pass" if all(rule["passed"] for rule in rules) else "block",
        "candidate": evidence.candidate,
        "dataset": evidence.dataset,
        "evaluator": evidence.evaluator,
        "total_cases": total,
        "passed_cases": passed,
        "rules": rules,
        "failed_case_ids": sorted(case for case, ok in evidence.cases.items() if not ok),
    }
