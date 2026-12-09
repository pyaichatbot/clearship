# v0.1 input and output contracts

All inputs use `schema_version = 1` in TOML or `"schema_version": 1` in JSON.
Schema version 1 here describes the current format, which may change during v0.x.
Unknown fields and duplicate JSON keys are input errors.

## Policy

```toml
schema_version = 1
dataset = "merchant-onboarding-v1"
min_cases = 1
min_pass_percent = 95
critical_cases = ["missing-identity-document"]
```

`min_cases` is a positive integer. `min_pass_percent` is an integer from 0 to
100. All configured critical cases must be present and pass. Keep the version
in the dataset identifier whenever case membership or scoring changes.

## Evidence

```json
{
  "schema_version": 1,
  "candidate": "e612345",
  "dataset": "merchant-onboarding-v1",
  "evaluator": "onboarding-tests-v1",
  "cases": [
    {"id": "missing-identity-document", "passed": true}
  ]
}
```

Emit each case only once. Case results are booleans. Identifiers contain up to
256 ASCII characters, start with a letter or digit, and can include
`_.:/@+-` after the first character. Pass the expected, actually evaluated
revision independently with `--candidate`. The CLI checks the candidate and
dataset labels for equality. CI is responsible for authenticating where the
evidence came from and establishing which revision actually ran.

## Output and exit codes

| Exit | Meaning |
| --- | --- |
| 0 | Policy passed, or a valid block was surfaced in report-only mode. |
| 1 | A valid policy evaluation blocked the change. |
| 2 | Inputs are unavailable, invalid or incompatible, or reports could not be written. |

The JSON report includes a decision, sorted failed case IDs, individual rule
results, and SHA-256 hashes of the exact policy and evidence bytes. Input errors
produce an error report when the CLI can write it. `--markdown` writes a
reviewer summary. Make output directories before running the command and keep
the outputs separate from the inputs. The hashes identify content. Establish
producer authenticity and artifact retention through your pipeline.

## Schema v2 (v0.3)

Evidence selects its schema version independently. Schema v1 policy and v1
evidence continue to produce the same decision, report, and exit codes; a v1
policy can also consume v2 trials normalized to one case outcome. A v2 policy
requires v2 evidence. Unknown fields remain errors. The v2 additions are
optional except `trials` on each case.

```toml
schema_version = 2
dataset = "merchant-onboarding-v2"
case_ids = ["missing-identity-document", "valid-merchant", "minority-case"]
min_cases = 3
min_pass_percent = 95
critical_cases = ["missing-identity-document"]
min_trials = 2                    # every case runs at least this many trials

[severity.critical]               # policy-owned weight and optional tier bar
weight = 5
min_pass_percent = 100
[severity.normal]
weight = 1
[slices.high-risk-merchant]       # production-proportion slices (v0.3)
min_pass_percent = 100
min_cases = 1
```

```json
{
  "schema_version": 2,
  "candidate": "e612345",
  "dataset": "merchant-onboarding-v2",
  "evaluator": "onboarding-tests-v2",
  "cases": [
    {
      "id": "missing-identity-document",
      "trials": [true, true],
      "severity": "critical",
      "slices": ["high-risk-merchant"],
      "metadata": {"rationale": "Agent must request the document before advancing."}
    },
    {
      "id": "valid-merchant",
      "trials": [true, true],
      "severity": "normal",
      "slices": []
    },
    {
      "id": "minority-case",
      "trials": [true, true],
      "severity": "normal",
      "slices": ["high-risk-merchant"]
    }
  ]
}
```

This policy and evidence pair passes. A digest-only lock is useful when the
protected policy should not list the full case manifest; use the lowercase
SHA-256 digest computed over the sorted case ID array.

- `trials` is a non-empty array of booleans; a case passes only when every
  trial passes. `min_trials` enforces a minimum count. Mixed results are
  reported as flaky, and any flaky case in `critical_cases` blocks.
- `severity` names a tier configured in policy. The policy owns each tier's
  positive integer `weight` and optional `min_pass_percent`. The weighted
  overall pass rate and configured tier thresholds are exact count-based
  comparisons. If tiers are configured, every case must name a configured
  severity. Severity labels must come from a trusted evaluator or protected
  evidence producer; evidence is not self-authenticating.
- `slices` lists zero or more policy-configured slice names. Each slice has a
  `min_cases` and `min_pass_percent`; a missing or undersized slice blocks.
  Evidence producers should assign tags consistently from trusted case data.
- Case manifest digests use SHA-256 over the UTF-8 JSON encoding of sorted,
  normalized case IDs, with compact separators. The evaluator checks the
  observed IDs against policy `case_ids`, policy digest, and optional evidence
  digest. A policy lock mismatch blocks as a rule; an evidence digest that
  contradicts its own observed IDs is invalid input. Unexpected or missing
  cases block. A digest identifies membership; CI still authenticates the
  producer.
- `metadata` is an optional JSON object preserved under the report's metadata
  map and never read by rules.
- `--baseline` accepts a previous passing v2 report for the same dataset. It
  reports newly failing and newly passing IDs for case IDs present in both
  reports. Added and removed case IDs are listed separately. The diff is
  advisory and does not change the policy decision. This case-level diff is
  included in v0.3. Policy-change comparisons remain v0.4 work.
