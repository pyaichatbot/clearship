# Input and output contracts

Inputs use `schema_version` 1 or 2 in TOML and JSON; see [Schema v2](#schema-v2-v03).
These versions describe the current formats, which may change during v0.x.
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
# case_content_sha256 = "<64 hex>"  # optional: SHA-256 of the case contents (inputs, expected outputs, rubric)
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

`case_content_sha256` is an optional lowercase SHA-256 of the case contents:
inputs, expected outputs and the grading rubric, for example
`shasum -a 256 dataset.jsonl` over the file your evaluator reads. Clearship
does not read the dataset; compute the digest in the same protected job that
runs the evaluator, so the value changes whenever the contents change. It is
used only by the policy-change guard below.

- `trials` is a non-empty array of booleans; a case passes only when every
  trial passes. `min_trials` enforces a minimum count. Mixed results are
  reported as flaky, and any flaky case in `critical_cases` blocks.
- `severity` names a tier configured in policy. The policy owns each tier's
  positive integer `weight` and optional `min_pass_percent`. The weighted
  overall pass rate and configured tier thresholds are exact count-based
  comparisons. A tier with a threshold but no cases is skipped; lock the case
  set with `case_ids` when a tier must be present. If tiers are configured, every case must name a configured
  severity, unless the policy sets `default_severity = "<tier>"` (v0.6), which
  applies to cases with no `severity`. An unknown tier is still an error. Severity labels must come from a trusted evaluator or protected
  evidence producer; evidence is not self-authenticating.
- `slices` lists zero or more policy-configured slice names. Each slice has a
  `min_cases` and `min_pass_percent`; a missing or undersized slice blocks.
  Evidence producers should assign tags consistently from trusted case data.
- Case manifest digests use SHA-256 over the UTF-8 JSON encoding of sorted,
  normalized case IDs, with compact separators. The evaluator checks the
  observed IDs against policy `case_ids`, policy digest, and optional evidence
  digest. Every `critical_cases` entry must be in `case_ids`, or the policy
  is invalid. A policy lock mismatch blocks as a rule; an evidence digest that
  contradicts its own observed IDs is invalid input. Unexpected or missing
  cases block. A digest identifies membership; CI still authenticates the
  producer.
- `metadata` is an optional JSON object preserved under the report's metadata
  map and never read by rules. Deeply nested JSON is an input error (exit 2).
- `--baseline` accepts a previous passing v2 report for the same dataset. It
  reports newly failing and newly passing IDs for case IDs present in both
  reports. Added and removed case IDs are listed separately. The diff is
  advisory and does not change the policy decision. It requires v2 evidence.
  This case-level diff is included in v0.3. Policy-change comparisons use
  `--approved-policy` (v0.4).

### Schema v2 report

Any v2 input produces a report with `"schema_version": 2`; v1 policy with v1
evidence still produces the unchanged schema v1 report. A v2 report adds:

| Field | Meaning |
| --- | --- |
| `evidence_schema_version` | Always `2`. |
| `case_ids` | Sorted IDs of every evaluated case. |
| `case_manifest_sha256` | Digest of `case_ids`, computed as above. |
| `flaky_case_ids` | Cases with mixed trial results. |
| `metadata` | Per-case metadata, copied verbatim and never evaluated. |
| `baseline_diff`, `baseline_candidate` | Present only with `--baseline`: `newly_failing_case_ids`, `newly_passing_case_ids`, `added_case_ids`, `removed_case_ids`. |

A v2 policy reports these rules, in order: `minimum_cases`, `minimum_trials`
(when `min_trials` > 1), `weighted_pass_percent`, `severity:<tier>` (tiers with
a threshold and at least one case), `critical_coverage`, `critical_failures`,
`critical_flaky`, `locked_case_manifest` (when locked), and `slice:<name>`. A v1
policy keeps its four v1 rules. Error reports keep `"schema_version": 1`.

## Moving-bar guard and held-out suite (v0.4)

Both are opt-in and need a schema v2 policy. Without the new flags and table,
reports are unchanged.

### Policy-change guard

`--approved-policy last-approved.toml` compares the candidate policy with the
last approved policy and adds a `policy_change` rule. Its `case_ids` list each
change that is not provably as strict as before:

| Entry | Meaning |
| --- | --- |
| `schema_version`, `dataset` | Downgraded schema, or a renamed dataset. A rename is not a loosening only when both policies lock the same case list (`case_ids` or `case_manifest_sha256`) and carry the same `case_content_sha256`. |
| `case_content_sha256` | Removed or changed content digest: the cases or rubric changed. |
| `min_cases`, `min_pass_percent`, `min_trials` | Lower value. |
| `critical_cases:<id>` | Removed critical case. |
| `case_ids` | Removed or changed case lock. |
| `severity:<tier>` | Any weight change (a higher weight can raise the weighted pass rate too), added or removed tier, or lowered or removed tier threshold. |
| `default_severity` | Added, removed or changed. |
| `slices:<name>` | Removed slice, or lower `min_cases` or `min_pass_percent`. |
| `held_out` | Removed suite, changed dataset, evaluator or `weighting`, lower threshold, or larger gap limit. |

A loosened policy blocks (exit 1) unless `--policy-approval approval.json`
accepts these exact policy bytes:

```json
{"schema_version": 1, "policy_sha256": "<sha256 of the candidate policy file>", "approved_by": "release-owner"}
```

A matching approval passes the rule and records `approved_by`. An approval for
other bytes leaves the block in place, so any later edit to an approved file
needs either no approval (it is not looser than `--approved-policy`) or a new
one. Once a loosened policy is approved and merged, it becomes the protected
copy that later changes are compared against. A malformed approval, or an approval
without `--approved-policy`, is an input error (exit 2). The report adds
`approved_policy_sha256`. Read the approved policy from a protected revision
and produce the approval in a protected job or environment; the file does not
authenticate its author.

### Held-out suite

```toml
[held_out]
dataset = "merchant-onboarding-held-out-v1"   # must differ from dataset
evaluator = "protected-held-out-job"          # optional producer identity
min_pass_percent = 90
min_cases = 20                                # default 1
max_gap_percent = 10                          # optional warning limit
# weighting = "severity"                      # optional; default counts each case once
```

Pass the held-out evidence with `--held-out`. It must name the same candidate,
the configured dataset and, when set, the configured evaluator; otherwise the
input is an error. A policy with `[held_out]` and no `--held-out` is an error.
The rules `held_out_minimum_cases`, `held_out_pass_percent` (unweighted unless
`weighting = "severity"`, see below; a case passes when every trial passes) and `held_out_disjoint` (no case ID shared with
the dev evidence) can block. The report adds `held_out_evidence_sha256` and a
`held_out` summary with `gap_percent`: dev pass rate minus held-out pass rate.
`gap_warning` is true when the gap exceeds `max_gap_percent`. The warning
never changes the decision.

## Release manifest (v0.5)

`clearship manifest create` binds one release: the deployable artifact, the
behavior configuration (prompt, tools, skills and model ID), the policy,
evidence and passing report, one decision owner, the operating owners, a
rollback trigger and the rollout mode.

```sh
clearship manifest create \
  --artifact dist/agent.whl \
  --behavior prompt=prompts/system.md --behavior tools=tools.json --behavior skills=skills \
  --model-id claude-model-2026-01-01 \
  --policy agent-release.toml --evidence evidence.json --report clearship-report.json \
  --decision-owner release-owner --tech-lead tech-lead --sme-lead sme-lead \
  --rollback-trigger "critical errors above 1% for 15 minutes" \
  --rollout-mode canary --output release-manifest.json
```

Use `--artifact-digest sha256:<hex>` instead of `--artifact` for an image or
package built elsewhere. Each `--behavior NAME=PATH` can name a file or a
directory. A directory digest is the SHA-256 of its sorted
`<sha256>  <relative path>` lines; symbolic links are refused. `create`
refuses a report that is not `pass` or whose `policy_sha256` or
`evidence_sha256` does not match the given files. `--rollout-mode` is one of
`shadow`, `canary`, `staged` or `full`.

```json
{
  "schema_version": 1,
  "candidate": "<evaluated revision>",
  "artifact": {"path": "dist/agent.whl", "sha256": "<hex>"},
  "behavior": {"model_id": "claude-model-2026-01-01", "files": {"prompt": {"path": "prompts/system.md", "sha256": "<hex>"}}},
  "policy": {"path": "agent-release.toml", "sha256": "<hex>"},
  "evidence": {"path": "evidence.json", "sha256": "<hex>"},
  "report": {"path": "clearship-report.json", "sha256": "<hex>"},
  "decision_owner": "release-owner",
  "operating_owners": {"tech_lead": "tech-lead", "sme_lead": "sme-lead"},
  "rollback_trigger": "critical errors above 1% for 15 minutes",
  "rollout_mode": "canary"
}
```

`clearship manifest verify --manifest release-manifest.json` recomputes every
digest under `--root` (default: the current directory). `--model-id` is
required: pass the model ID the deployment will actually call. When the
manifest records only an artifact digest, `--artifact-digest` with the digest
about to be deployed is required too; without it verification is an input
error. It prints `verified`, the sorted `failures` and the
`manifest_sha256`.

| Exit | Meaning |
| --- | --- |
| 0 | Every digest matches and the owners, rollback trigger and rollout mode are present. |
| 1 | Verification failed. `failures` names each check: `artifact`, `behavior:<name>`, `model_id`, `policy`, `evidence`, `report`, `report_decision`, `report_bindings`, `decision_owner`, `operating_owners`, `rollback_trigger`, `rollout_mode`. A referenced file that is missing, replaced by a symbolic link or unreadable fails its check, and a report that is not valid JSON fails `report_decision`. |
| 2 | Bad input: the manifest itself is missing, not JSON or malformed, or a flag is invalid (for example a malformed `--artifact-digest`, or no `--artifact-digest` when the manifest records only a digest). |

The manifest identifies content. Store it with the release artifact in a
protected location and authenticate who produced it through your pipeline.

## Shadow evidence, data source and budgets (v0.6)

All fields are optional schema v2 additions. Unknown values are input errors.

Evidence:

| Field | Values |
| --- | --- |
| `stage` (top level) | `offline` or `shadow`. Shadow results come from running the candidate beside the current process and grading both on the same rubric. |
| `source` (per case) | `production-snapshot`, `shadow`, `historical` or `synthetic`. |
| `metrics` (per case) | `latency_ms` and `cost_usd`, finite non-negative numbers. |

Policy:

```toml
required_stage = "shadow"              # block unless evidence.stage matches
min_production_share_percent = 60      # cases with source production-snapshot or shadow
[budgets]
p95_latency_ms = 4000                  # nearest-rank p95 over measured cases
cost_per_case_usd = 0.05               # mean cost over measured cases
min_coverage = 0.9                     # optional, default 1.0: fraction of cases that must record each metric
[human_baseline]                       # needs --human-baseline
evaluator = "ops-review-2026-q1"       # optional: who graded the current process
max_drop_percent = 0                   # candidate may trail the current process by this much
min_shared_cases = 50                  # default 1
```

`--human-baseline current-process.json` takes the current process's results
in the evidence format: same `dataset`, graded on the same rubric. Its
`candidate` is a label such as `current-process` and is not compared with the
revision. The comparison uses only case IDs present in both files.

| Rule | Blocks when |
| --- | --- |
| `required_stage` | Evidence has no `stage` or a different one. Offline-only evidence is refused promotion when the policy requires `shadow`. |
| `production_share_percent` | The share of production-sourced cases is below the minimum. A case without `source` counts as not production. |
| `budget:p95_latency_ms`, `budget:cost_per_case_usd` | The measured value exceeds the budget. The budget is measured over the cases that record the metric. A smaller fraction of cases recording it than `min_coverage` (default 1.0), or none at all, is an input error (exit 2) that says how many cases lack it. When some cases lack the metric, the rule adds `measured_cases`. |
| `human_baseline` | Fewer than `min_shared_cases` cases are shared, or the candidate's pass rate on the shared cases is below the current process's rate minus `max_drop_percent`. `case_ids` lists cases the current process passed and the candidate failed. A missing, mismatched-dataset or wrong-evaluator baseline file is an input error. |

Comparisons are exact. The moving-bar guard treats a removed `required_stage`,
a lower share, a removed or weaker `[human_baseline]`, a removed or raised
budget, and a lower `min_coverage` as loosenings. The report adds
`human_baseline_evidence_sha256`.

#### Weighting held-out and human-baseline rates

Held-out and human-baseline pass rates count each case once by default.
`weighting = "severity"` in `[held_out]` or `[human_baseline]` weights each
case by its tier's `weight` instead, as the dev `weighted_pass_percent` does.
It needs tiers in `[severity]` and a configured tier on every case in both
suites, from the case's `severity` or the policy's `default_severity`;
otherwise the check exits 2. Under `[held_out]` the dev side of `gap_percent`
uses the same weighting. Under `[human_baseline]` a shared case must have the
same tier in both files. The moving-bar guard treats adding or removing
`weighting` as a loosening of that section.

### Planned

- `critical_trials`: a lower pass count for critical cases than every trial.
  Critical cases must pass every trial today.
