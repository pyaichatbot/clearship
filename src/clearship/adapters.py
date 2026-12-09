"""Convert eval-tool output into schema v2 evidence.

Field mappings follow the promptfoo output docs (output format version 3) and
the Inspect AI EvalLog docs (log format version 2), read 2026-12-09. They are
built from documentation and hand-made fixtures, not yet from real runs.
Case IDs come only from explicit IDs, never from row positions, so locked case
sets and baseline diffs stay stable when tests are reordered.
"""

from clearship.policy import Evidence, InputError

_TRUE = {"C", True}
_FALSE = {"I", False}


def _labels(metadata):
    """Pass through severity and slices only when the tool output names them."""
    if not isinstance(metadata, dict):
        return {}
    return {key: metadata[key] for key in ("severity", "slices") if key in metadata}


def _evidence(rows, candidate, dataset, evaluator):
    cases = {}
    for case_id, passed, labels in rows:
        case = cases.setdefault(case_id, {"id": case_id, "trials": [], **labels})
        if {k: v for k, v in case.items() if k not in ("id", "trials")} != labels:
            raise InputError(f"case {case_id} has different severity or slices across trials")
        case["trials"].append(passed)
    if not cases:
        raise InputError("eval output contains no results")
    value = {
        "schema_version": 2,
        "candidate": candidate,
        "dataset": dataset,
        "evaluator": evaluator,
        "cases": [cases[case_id] for case_id in sorted(cases)],
    }
    Evidence.parse(value)  # never emit evidence the gate would reject
    return value


def promptfoo(data, candidate, dataset, evaluator):
    """Map promptfoo `--output results.json` rows; each repeat row is one trial."""
    if not isinstance(data, dict):
        raise InputError("promptfoo output must be a JSON object")
    rows = data.get("results")
    if isinstance(rows, dict):
        rows = rows.get("results")
    if not isinstance(rows, list):
        raise InputError("promptfoo output must contain results.results or a results array")
    providers = set()
    parsed = []
    for row in rows:
        if not isinstance(row, dict):
            raise InputError("promptfoo result rows must be objects")
        test = row.get("testCase") if isinstance(row.get("testCase"), dict) else {}
        metadata = test.get("metadata")
        case_id = metadata.get("id") if isinstance(metadata, dict) else None
        if case_id is None:
            raise InputError(
                f"promptfoo test {row.get('testIdx', '?')} has no metadata.id; "
                "add `metadata: {id: <stable-case-id>}` to every test"
            )
        if type(row.get("success")) is not bool:
            raise InputError(f"promptfoo test {case_id} has no boolean success")
        provider = row.get("provider")
        providers.add((str(provider.get("id") if isinstance(provider, dict) else provider), row.get("promptIdx")))
        parsed.append((case_id, row["success"], _labels(metadata)))
    if len(providers) > 1:
        raise InputError("promptfoo output mixes providers or prompts; evaluate one candidate per output file")
    return _evidence(parsed, candidate, dataset, evaluator)


def inspect(data, candidate, dataset, evaluator, scorer=None):
    """Map an Inspect AI JSON eval log; each epoch of a sample is one trial."""
    if not isinstance(data, dict):
        raise InputError("Inspect log must be a JSON object")
    if data.get("status") != "success":
        raise InputError(f"Inspect log status is {data.get('status')!r}; only a successful eval is evidence")
    samples = data.get("samples")
    if not isinstance(samples, list):
        raise InputError("Inspect log has no samples; write it with --log-format json and keep samples")
    parsed = []
    for sample in samples:
        if not isinstance(sample, dict) or sample.get("id") is None:
            raise InputError("every Inspect sample needs an explicit id")
        case_id = str(sample["id"])
        scores = sample.get("scores")
        if not isinstance(scores, dict) or not scores:
            raise InputError(f"Inspect sample {case_id} has no scores")
        if scorer is None and len(scores) != 1:
            raise InputError(f"Inspect sample {case_id} has several scorers; choose one with --scorer")
        score = next(iter(scores.values())) if scorer is None else scores.get(scorer)
        value = score.get("value") if isinstance(score, dict) else None
        if type(value) is int and value in (0, 1):
            value = bool(value)
        if type(value) not in (bool, str) or value not in _TRUE | _FALSE:
            raise InputError(
                f"Inspect sample {case_id} score {value!r} is not pass/fail; "
                "use a scorer that returns C/I, true/false, or 1/0"
            )
        parsed.append((case_id, value in _TRUE, _labels(sample.get("metadata"))))
    return _evidence(parsed, candidate, dataset, evaluator)
