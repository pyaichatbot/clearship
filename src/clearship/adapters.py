"""Convert eval-tool output into schema v2 evidence.

Field mappings follow the promptfoo output docs (output format version 3),
the Inspect AI EvalLog docs (log format version 2), read 2026-12-09, and the
DeepEval saved test run, and the Langfuse experiment-items API (Python SDK
5.3.0 models). They were checked against real runs of promptfoo
0.127.0, Inspect AI 0.3.296 and DeepEval 4.3.7.
Case IDs come only from explicit IDs, never from row positions, so locked case
sets and baseline diffs stay stable when tests are reordered.
"""

import json
import re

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


_REQUIREMENT = re.compile(r"^(?P<name>[^\s=<>!@|]+)(?:(?P<op>>=|<=|=)(?P<value>.+))?$")


def langfuse_requirement(text):
    """Parse one --require rule: NAME, NAME>=N, NAME<=N, NAME=a|b or NAME=@item.path."""
    from fractions import Fraction

    match = _REQUIREMENT.fullmatch(text.strip())
    if match is None:
        raise InputError(f"--require {text!r} must be NAME, NAME>=N, NAME<=N, NAME=label[|label] or NAME=@field")
    name, op, value = match.group("name", "op", "value")
    if op in (">=", "<="):
        try:
            return name, op, Fraction(value.strip())
        except (ValueError, ZeroDivisionError):
            raise InputError(f"--require {text!r}: {value!r} is not a decimal number") from None
    if op == "=":
        value = value.strip()
        if value.startswith("@"):
            if len(value) == 1:
                raise InputError(f"--require {text!r}: name the item field after @")
            return name, "@", value[1:]
        labels = [part.strip() for part in value.split("|")]
        if not all(labels):
            raise InputError(f"--require {text!r} has an empty label")
        return name, "=", frozenset(labels)
    return name, None, None


def _langfuse_items(data):
    """Return experiment items from one experiment-items response or a JSON array of pages."""
    pages = data if isinstance(data, list) else [data]
    items = []
    for page in pages:
        if not isinstance(page, dict) or not isinstance(page.get("data"), list):
            raise InputError(
                "Langfuse input is not a page of GET /api/public/experiment-items response, "
                "or a JSON array of its pages, each with a data array"
            )
        items.extend(page["data"])
    meta = pages[-1].get("meta") if pages else None
    if isinstance(meta, dict) and meta.get("cursor"):
        raise InputError("the last Langfuse page has a next cursor; fetch every page and pass them as a JSON array")
    return items


def langfuse(data, candidate, dataset, evaluator, requirements, severity_field=None, slices_field=None):
    """Map Langfuse experiment items with their scores; a case passes when every --require rule holds.

    Read GET /api/public/experiment-items with fields=core,dataset,scores
    (and itemMetadata or io when a rule or label reads them). The case ID is
    experimentItemId, the dataset item ID; repeated items are trials. Each
    rule names one score, so an LLM judge, a code evaluator and a decision
    model can all be required on the same trace.
    """
    if not requirements:
        raise InputError("langfuse needs at least one --require rule naming a score")
    names = [name for name, _, _ in requirements]
    if len(set(names)) != len(names):
        raise InputError("give each score in --require only once")
    experiments = set()
    seen = set()
    parsed = []
    for index, item in enumerate(_langfuse_items(data), 1):
        if not isinstance(item, dict):
            raise InputError(f"Langfuse item {index} is not an object")
        case_id = item.get("experimentItemId")
        if not isinstance(case_id, str) or not case_id:
            raise InputError(f"Langfuse item {index} has no experimentItemId")
        if item.get("id") in seen:
            raise InputError(f"Langfuse item {item.get('id')} appears twice; a page was passed more than once")
        seen.add(item.get("id"))
        experiments.add(item.get("experimentId"))
        scores = item.get("scores")
        if not isinstance(scores, list):
            raise InputError(f"Langfuse item {case_id} has no scores; request fields=core,dataset,scores")
        by_name = {}
        for score in scores:
            if not isinstance(score, dict) or not isinstance(score.get("name"), str):
                raise InputError(f"Langfuse item {case_id} has a score without a name")
            if score["name"] in names:
                if score["name"] in by_name:
                    raise InputError(f"Langfuse item {case_id} has score {score['name']!r} twice; keep one per trace")
                by_name[score["name"]] = score
        passed = True
        for name, op, expected in requirements:
            score = by_name.get(name)
            if score is None:
                raise InputError(f"Langfuse item {case_id} has no {name!r} score; the evaluator may not have run")
            passed = _langfuse_rule(case_id, score, op, expected, item) and passed
        labels = {}
        for key, path in (("severity", severity_field), ("slices", slices_field)):
            if path is not None and _item_field(item, path) not in (None, ""):
                labels[key] = _item_field(item, path)
        parsed.append((case_id, passed, labels))
    if len(experiments) > 1:
        raise InputError("Langfuse input mixes experiments; filter with experimentId so one run is one candidate")
    return _evidence(parsed, candidate, dataset, evaluator)


def _item_field(item, path):
    """Read a dotted path; Langfuse returns input, output and expectedOutput as JSON-encoded strings."""
    value = item
    for part in path.split("."):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                return None
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _langfuse_rule(case_id, score, op, expected, item):
    from fractions import Fraction

    kind, value, name = score.get("dataType"), score.get("value"), score["name"]
    if op is None:
        if kind != "BOOLEAN" or type(value) is not bool:
            raise InputError(f"score {name!r} is {kind}, not BOOLEAN; give a threshold or a label to compare")
        return value
    if op in (">=", "<="):
        if kind != "NUMERIC" or type(value) not in (int, float):
            raise InputError(f"score {name!r} is {kind}, not NUMERIC; a threshold needs a numeric score")
        value = Fraction(str(value))
        return value >= expected if op == ">=" else value <= expected
    if kind != "CATEGORICAL" or not isinstance(value, str):
        raise InputError(f"score {name!r} is {kind}, not CATEGORICAL; a label rule needs a categorical score")
    if op == "@":
        wanted = _item_field(item, expected)
        wanted = [wanted] if isinstance(wanted, str) else wanted
        if not isinstance(wanted, list) or not wanted or not all(isinstance(label, str) for label in wanted):
            raise InputError(f"Langfuse item {case_id} has no expected label at {expected}")
        expected = frozenset(wanted)
    return value in expected
