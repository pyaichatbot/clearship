"""Convert eval-tool output into schema v2 evidence.

Field mappings follow the promptfoo output docs (output format version 3),
the Inspect AI EvalLog docs (log format version 2), read 2026-12-09, and the
DeepEval saved test run. They were checked against real runs of promptfoo
0.127.0, Inspect AI 0.3.296 and DeepEval 4.3.7.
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


def deepeval(data, candidate, dataset, evaluator):
    """Map a DeepEval saved test run (DEEPEVAL_RESULTS_FOLDER); test cases sharing a name are trials.

    Checked against DeepEval 4.3.7. A case passes when DeepEval marks it
    successful, that is when every metric on it passed.
    """
    if not isinstance(data, dict) or not isinstance(data.get("testCases"), list):
        raise InputError("DeepEval output must be a saved test run with a testCases array (set DEEPEVAL_RESULTS_FOLDER)")
    if data.get("conversationalTestCases"):
        raise InputError("DeepEval conversational test cases are not supported; export single-turn test cases")
    parsed = []
    for row in data["testCases"]:
        if not isinstance(row, dict):
            raise InputError("DeepEval test cases must be objects")
        name = row.get("name")
        if not isinstance(name, str) or not name or name == f"test_case_{row.get('order')}":  # DeepEval's positional default
            raise InputError(
                f"DeepEval test case {row.get('order', '?')} has no stable name; "
                "pass LLMTestCase(name=<stable-case-id>, ...)"
            )
        if type(row.get("success")) is not bool:
            raise InputError(f"DeepEval test case {name} has no boolean success; a metric may have errored")
        parsed.append((name, row["success"], _labels(row.get("metadata"))))
    return _evidence(parsed, candidate, dataset, evaluator)


def _field(record, path):
    value = record
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def rows(records, candidate, dataset, evaluator, id_field, pass_field=None, score_field=None,
         min_score=None, severity_field=None, slices_field=None, text=False):
    """Map generic result rows (JSON array, JSONL or CSV) by named fields; repeated IDs are trials.

    `text` marks CSV input, whose values arrive as strings: booleans must be
    true/false/1/0, scores decimal numbers, and slices `;`-separated.
    """
    from fractions import Fraction

    if (pass_field is None) == (score_field is None):
        raise InputError("give exactly one of --pass-field or --score-field")
    if score_field is not None and min_score is None:
        raise InputError("--score-field needs --min-score")
    if not isinstance(records, list):
        raise InputError("row input must be a JSON array, JSON lines, or CSV")
    threshold = Fraction(str(min_score)) if min_score is not None else None
    parsed = []
    for index, record in enumerate(records, 1):
        if not isinstance(record, dict):
            raise InputError(f"row {index} is not an object")
        case_id = _field(record, id_field)
        if isinstance(case_id, int) and not isinstance(case_id, bool):
            case_id = str(case_id)
        if not isinstance(case_id, str) or not case_id:
            raise InputError(f"row {index} has no {id_field}; every row needs a stable case ID")
        if pass_field is not None:
            value = _field(record, pass_field)
            if text and value in ("true", "false", "1", "0"):
                value = value in ("true", "1")
            if type(value) is not bool:
                raise InputError(f"row {index} ({case_id}) {pass_field} must be true or false")
            passed = value
        else:
            value = _field(record, score_field)
            try:
                if type(value) is bool or not (text and isinstance(value, str) or type(value) in (int, float)):
                    raise ValueError
                score = Fraction(str(value).strip())
            except (ValueError, ZeroDivisionError):
                raise InputError(f"row {index} ({case_id}) {score_field} must be a number") from None
            passed = score >= threshold
        labels = {}
        if severity_field is not None and _field(record, severity_field) not in (None, ""):
            labels["severity"] = _field(record, severity_field)
        if slices_field is not None and _field(record, slices_field) not in (None, ""):
            value = _field(record, slices_field)
            labels["slices"] = [part.strip() for part in value.split(";") if part.strip()] if text and isinstance(value, str) else value
        parsed.append((case_id, passed, labels))
    return _evidence(parsed, candidate, dataset, evaluator)
