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

## Planned schema v2

Not implemented. This section records the v0.3–v0.6 design so adapters can
prepare for it. Every v2 field is optional. A policy without the new fields
evaluates v1 and v2 evidence exactly as v1 does today.

```toml
schema_version = 2
dataset = "merchant-onboarding-v2"
case_manifest_sha256 = "…"        # locks case membership (v0.3)
min_cases = 50
min_pass_percent = 95
critical_cases = ["missing-identity-document"]
min_trials = 3                    # every case runs at least this many trials
critical_trials = "all"           # critical cases must pass every trial

[severity.major]                  # error-cost tiers (v0.3)
min_pass_percent = 98
[slices.high-risk-merchant]       # production-proportion slices (v0.3)
min_pass_percent = 97
min_cases = 10
[held_out]                        # separate suite and producer (v0.4)
dataset = "merchant-onboarding-holdout-v2"
min_pass_percent = 93
[budgets]                         # shadow or offline measurements (v0.6)
p95_latency_ms = 20000
cost_per_case_usd = 0.40
```

```json
{
  "schema_version": 2,
  "candidate": "e612345",
  "dataset": "merchant-onboarding-v2",
  "evaluator": "onboarding-tests-v2",
  "stage": "offline",
  "source": "production-snapshot",
  "case_manifest_sha256": "…",
  "cases": [
    {
      "id": "missing-identity-document",
      "trials": [true, true, true],
      "severity": "critical",
      "slices": ["high-risk-merchant"],
      "metrics": {"latency_ms": 8200, "cost_usd": 0.21},
      "metadata": {"rationale": "Agent must request the document before advancing."}
    }
  ]
}
```

- `trials` replaces `passed` for multi-trial runs. A case passes when every
  trial passes unless the policy sets a lower count. The report lists flaky
  cases, those with mixed trial results, separately from failing ones.
- `severity` lets the policy weight errors by cost, as the acceptance criteria
  should. Critical cases from `critical_cases` keep their v1 meaning.
- `case_manifest_sha256` is the digest of the sorted case IDs. A mismatch with
  the policy is an input error, so evidence cannot drop failing cases.
- `stage` is `offline` or `shadow`. `source` is `production-snapshot`,
  `synthetic`, or `shadow`. Policy can require a stage before promotion and a
  minimum production-snapshot share.
- `metadata` is preserved in the report and never read by rules. It carries
  grader rationale and labels without loosening the strict field check.
- Baseline diff and policy-change checks take the last approved report as an
  extra input (`--baseline`). They compare digests and thresholds only.
