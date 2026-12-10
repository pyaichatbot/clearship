# Integrate Clearship

## Choose a starting level

Start small and add checks when a real incident or audit asks for them. Each
level is a copy-and-edit policy in
[`examples/policies`](../examples/policies/).

| Level | Policy | Enforces | Leaves to you |
| --- | --- | --- | --- |
| Individual | [`starter.toml`](../examples/policies/starter.toml) | Minimum cases, pass rate, critical cases. Run with `--report-only` first. | Who may edit the policy and CI. |
| Startup or team | [`team.toml`](../examples/policies/team.toml) | Adds severity weights, `default_severity` for exports with no severity column, a cost budget, and the moving-bar guard with `--approved-policy`. | Branch protection and review on the policy and gate workflow. |
| Enterprise | [`enterprise.toml`](../examples/policies/enterprise.toml) | Adds a locked case list, shadow evidence from production traffic, held-out suite, comparison with the current process, latency budget, and promotion by digest. | Trusted evidence producers, protected environments, and a gate the change cannot edit. |

Edge cases to know before you enforce:

- **Solo maintainer.** GitHub does not let you approve your own pull request,
  so code-owner review cannot protect the gate from you. For one person the
  moving-bar guard records intent; it is not a control. That is usually fine.
- **Deliberate policy change.** Lowering the bar blocks with `policy_change`
  until someone approves those exact policy bytes. On GitHub, run an approval
  job behind an environment with required reviewers when the pull request has
  a label such as `policy-change`, write `approval.json` from the approver's
  login, and pass it as `policy-approval`. Turn on "Prevent self-review" for
  teams; leave it off only when one person owns the project.
- **Partial telemetry.** By default a budget needs its metric on every case.
  Set `min_coverage` in `[budgets]` (for example 0.9) to measure the cases
  that have it; below that fraction the check exits 2 and says how many cases
  lack it.
- **New dataset version.** Renaming `dataset` needs approval unless both the
  old and new policy lock the same case list (`case_ids` or
  `case_manifest_sha256`) and carry the same `case_content_sha256`, the digest
  of the case inputs, expected outputs and rubric. Have the protected eval job
  compute it, for example `shasum -a 256 dataset.jsonl`, so a changed rubric
  changes the digest and the rename needs approval.
- **Cost of repeated trials.** `min_trials` above 1 multiplies eval cost. Keep
  it at 1 and list only the cases that must not be flaky in `critical_cases`;
  raise it when you can afford it.
- **No package index.** The GitHub Action runs its bundled CLI and the GitLab
  components install a wheel you supply, so neither installs anything at run
  time. Air-gapped GitHub Enterprise Server still needs the Action mirrored.
- **Not yet tested live:** pull requests from forks, Dependabot, and merge
  queues or merge trains. Try these in report-only mode before you require the
  gate.

## Start with your existing evaluator

1. Run evals on a known revision and export the result to
   [the evidence format](contracts.md). Set `candidate` to the revision the
   evaluator actually checked, and pass that revision separately to Clearship.
2. Check in an `agent-release.toml` policy and install a trusted Clearship
   wheel. Use `--report-only` during calibration; do not make a merge check
   required until you have verified the provider's blocked outcome.
3. Run `clearship doctor --policy agent-release.toml --evidence evidence.json
   --candidate "$EVALUATED_REVISION"`. It prints one `ok` or `FAIL` line per
   check (Python version, installed copy, policy, evidence, and whether they
   fit together) and exits 2 on any failure.
4. Replay one expected block and one pass. Keep the policy in a protected
   source when it controls a merge decision. Keep evidence and reports free of
   prompts, customer payloads, credentials, and personal data.

For an existing CI job, this keeps the v0.1 interface intact:

```sh
clearship check \
  --policy agent-release.toml \
  --evidence evidence.json \
  --candidate "$EVALUATED_REVISION" \
  --report clearship-report.json \
  --markdown clearship-report.md
```

During calibration, add `--report-only` and inspect the JSON decision and
Markdown summary. Remove it before making the job a required check.

For schema v2, use a v2 policy and evidence together. Configure the expected
case set, severity weights and slice thresholds in the protected policy. The
evaluator must assign severity and slice labels from trusted inputs. Optional
`--baseline last-approved-report.json` adds an advisory case-level diff to the
report; it does not alter the policy decision. Keep the baseline report from a
prior schema v2 run on the same dataset. In the Action, set the `baseline`
input; the PR comment then lists newly failing and newly passing cases.

### promptfoo, Inspect AI and DeepEval

`clearship adapt` turns promptfoo, Inspect AI or DeepEval output into schema v2
evidence. Each repeat, epoch or same-named DeepEval test case becomes one trial.

```sh
promptfoo eval --repeat 3 --output results.json
clearship adapt promptfoo --input results.json --candidate "$EVALUATED_REVISION" \
  --dataset merchant-onboarding-v2 --evaluator promptfoo-onboarding-v1 --output evidence.json

inspect eval task.py --epochs 3 --log-format json --log-dir logs
clearship adapt inspect --input logs/<log>.json --candidate "$EVALUATED_REVISION" \
  --dataset merchant-onboarding-v2 --evaluator inspect-onboarding-v1 --output evidence.json

DEEPEVAL_RESULTS_FOLDER=deepeval-results python run_evals.py   # calls deepeval evaluate(...)
clearship adapt deepeval --input deepeval-results/test_run_<timestamp>.json --candidate "$EVALUATED_REVISION" \
  --dataset merchant-onboarding-v2 --evaluator deepeval-onboarding-v1 --output evidence.json
```

| Tool | Case ID | Pass | Severity and slices |
| --- | --- | --- | --- |
| promptfoo | `metadata.id` on every test; required | `success` per result row | `metadata.severity`, `metadata.slices` |
| Inspect AI | sample `id`; required | score `C`/`I`, `true`/`false`, or `1`/`0` from the only scorer or `--scorer` | sample `metadata.severity`, `metadata.slices` |
| DeepEval | `LLMTestCase(name=...)`; required, DeepEval's default `test_case_<n>` is refused | test case `success` (every metric passed) | `additional_metadata` `severity`, `slices` |

The adapter never derives a case ID from a row position, so reordering tests
keeps locked case sets and baseline diffs stable. It exits 2 with a fix when an
ID is missing, a score is not pass/fail, an Inspect log did not finish, or a
promptfoo file mixes providers or prompts. The mappings follow the promptfoo output
format version 3 and Inspect log format version 2 docs. On 2026-12-09 both were
checked against real offline runs: promptfoo 0.127.0 (`echo` provider,
`--repeat 3`) and Inspect AI 0.3.296 (`mockllm`, `--epochs 3`). Repeats and
epochs became trials, `severity` and `slices` metadata carried over, and two
prompts in one promptfoo file or a missing `metadata.id` failed with a clear
error. DeepEval 4.3.7 was run offline with a deterministic custom metric and no
API keys: test cases sharing a `name` became trials, metadata carried over, and
an unnamed case failed with a clear error. Conversational test cases and test
cases whose metric errored are refused. Inspect writes binary `.eval` logs by default; pass `--log-format json`
or convert with `inspect log convert --to json --output-dir <dir>`.

### Langfuse experiments

`clearship adapt langfuse` reads a Langfuse experiment (a dataset run) with the
scores Langfuse's evaluators wrote on each trace: an LLM-as-a-judge score, a
code evaluator, a decision model's label, or scores your own code sent. You
choose which scores a case must meet with `--require`; a case passes only when
every rule holds.

```sh
# every page of one experiment, scores included
cursor=; n=0; rm -f page-*.json
while :; do
  n=$((n + 1))
  set --; [ -n "$cursor" ] && set -- --data-urlencode "cursor=$cursor"   # portable across sh, bash and zsh
  curl -sf -u "$LANGFUSE_PUBLIC_KEY:$LANGFUSE_SECRET_KEY" -G "$LANGFUSE_HOST/api/public/experiment-items" \
    --data-urlencode "experimentId=$EXPERIMENT_ID" --data-urlencode "fromStartTime=$RUN_STARTED_AT" \
    --data-urlencode "fields=core,dataset,io,itemMetadata,scores" --data-urlencode "limit=100" \
    "$@" > "page-$n.json"
  cursor=$(jq -r '.meta.cursor // empty' "page-$n.json")
  [ -n "$cursor" ] || break
done
jq -s . $(ls page-*.json | sort -t- -k2 -n) > experiment-items.json

clearship adapt langfuse --input experiment-items.json --candidate "$EVALUATED_REVISION" \
  --dataset merchant-onboarding-v2 --evaluator langfuse-onboarding-v1 \
  --require "task_solved>=0.8" --require right_tools --require "outcome=@expectedOutput.outcome" \
  --severity-field experimentItemMetadata.severity --output evidence.json
```

| Rule | Score type | Passes when |
| --- | --- | --- |
| `NAME` | Boolean | the score is true |
| `NAME>=N`, `NAME<=N` | Numeric | the score meets the bound, compared exactly |
| `NAME=label` or `NAME=a\|b` | Categorical | the label is one of those given |
| `NAME=@field` | Categorical | the label equals the item's expected label, such as `@expectedOutput.outcome` or `@experimentItemMetadata.expected_outcome` |

The case ID is `experimentItemId`, which is the dataset item ID. Give dataset
items stable IDs (`create_dataset_item(id="missing-identity-document", ...)`)
so case lists and baseline diffs survive a re-upload. Repeated items become
trials. `--severity-field` and `--slices-field` read any item field, usually
`experimentItemMetadata`. The adapter exits 2 with a fix when a required score
is missing on a trace (the evaluator did not run), a score name appears twice
on one trace, a rule does not fit the score type, the file mixes experiments,
or the last page still has a next cursor. Langfuse returns `expectedOutput`,
`input` and `output` as JSON-encoded strings; the adapter decodes them when a
path reaches into one. Decision-model yes/no questions write
a numeric probability, so gate them with `NAME>=0.5` or another bound.

Checked on 2026-12-10 against a real export from self-hosted Langfuse 4.95.0
and Python SDK 5.3.0 (`scripts/langfuse-sample-export.py`, no model API key):
NUMERIC, BOOLEAN and CATEGORICAL scores across two pages mapped to the
expected cases, and the critical case blocked in `clearship check`. Langfuse's
hosted LLM judge and decision-model evaluators write the same score types; the
sample used scores sent from SDK evaluators.

Scores on live production traces have no dataset item, so they are not offline
evidence. Use them for the shadow stage once you assign stable case IDs.

### Any other tool: result rows

If your eval tool can export one row per result as a `.json` array, `.jsonl`
or `.csv` file, `clearship adapt rows` maps it by field name, so you do not
need a Clearship adapter for that tool.

```sh
# boolean result per row
clearship adapt rows --input results.jsonl --id-field test_id --pass-field success \
  --candidate "$EVALUATED_REVISION" --dataset support-agent-v3 --evaluator my-tool-1.2 --output evidence.json

# numeric score per row
clearship adapt rows --input scores.csv --id-field case_id --score-field faithfulness --min-score 0.8 \
  --candidate "$EVALUATED_REVISION" --dataset rag-v2 --evaluator my-tool-1.2 --output evidence.json
```

| Option | Meaning |
| --- | --- |
| `--id-field` | Required. Stable case ID; use dots for nested JSON fields, such as `input.id`. |
| `--pass-field` | Boolean result. CSV accepts `true`, `false`, `1`, `0`. |
| `--score-field` with `--min-score` | Numeric score; a score at or above the minimum passes. Compared exactly. |
| `--severity-field`, `--slices-field` | Optional labels. CSV slices are `;`-separated. Without a severity column, set `default_severity` in the policy. |
| `--mapping file.toml` | Read the options above from your own field map, copied from the [template](../examples/mappings/template.toml). |
| `--preset <name>` | Read them from a field map that ships with Clearship. No tool presets ship yet; see [Add a preset for your eval tool](presets.md). |

`--mapping` and `--preset` are mutually exclusive. A flag given on the command
line overrides the same option in either file. An unknown preset name exits 2
and lists the presets that ship.

Rows with the same ID become trials of one case. The field names above are
examples; use the names in your export. Export one candidate per
file. The adapter does not call any tool's API. Only promptfoo, Inspect AI,
DeepEval and Langfuse have been checked against real runs, each through its own adapter.

## GitHub Actions

The `pyaichatbot/clearship` Action is the gate. Add it after the step that
produces evidence:

```yaml
- uses: pyaichatbot/clearship@<full-commit-sha>
  with:
    policy: trusted/agent-release.toml
    evidence: ${{ runner.temp }}/evidence.json
```

| Input | Default | Meaning |
| --- | --- | --- |
| `policy` | required | Acceptance policy, read from a protected revision. |
| `evidence` | required | Evidence JSON from your evaluator. |
| `candidate` | PR head SHA, else `github.sha` | Revision the evidence must name. |
| `baseline` | empty | Last approved schema v2 report; adds an advisory diff, never changes the decision. |
| `held-out` | empty | Held-out evidence from a protected job; required when the policy has `[held_out]`. |
| `human-baseline` | empty | Current process results on the same cases; required when the policy has `[human_baseline]`. |
| `approved-policy` | empty | Last approved policy from a protected revision; a loosened policy then blocks. |
| `policy-approval` | empty | JSON approval that accepts the exact candidate policy bytes. |
| `report-only` | `false` | Report a block without failing the job. |
| `upload` | `true` | Upload the JSON decision for the publisher. |
| `artifact-name` | `clearship-decision-<run attempt>` | Artifact name for the decision. |
| `python` | `python3` | Interpreter, 3.11 or later. Nothing is installed. |

Outputs are `decision` (`pass`, `block` or `error`), `exit-code` (0, 1 or 2)
and `report`. The Action runs the CLI bundled at the pinned commit with
`python -P`, so files in the workspace cannot shadow its modules. A block fails
the step with exit 1, and an execution error fails it with exit 2.

The reference is split into two workflows:

- [Gate workflow](../examples/consumers/github/.github/workflows/clearship-gate.yml)
  uses only `contents: read`. It checks out the pull-request base SHA for the
  policy and the pull-request head for fixture data, binds the evidence to the
  actual pull-request SHA, and runs the Action. The fixture producer does not
  execute candidate application code. The demo fixture is read from the
  pull-request head, so the PR author controls it: it is demo-only, and a real
  setup needs a trusted evidence producer. Replace `candidate-fixture.json`
  with the contents of `blocked.json` to replay a block, then restore it to
  replay a pass. Markdown goes to the step summary.
- [Publisher workflow](../examples/consumers/github/.github/workflows/clearship-publish.yml)
  runs on `workflow_run`, serializes updates per pull request, and grants
  `pull-requests: write` only to that downstream job. It uses the
  `pyaichatbot/clearship/publish` Action from the same pinned commit and posts
  a validated decision comment. Require the upstream job status separately.

Copy the workflow pair into the consumer repository. Adjust the policy path
and fixture producer for that repository's protected policy and evaluator
output. The sample switches decisions by changing only this file:

```sh
cp examples/merchant-onboarding/blocked.json examples/merchant-onboarding/candidate-fixture.json
cp examples/merchant-onboarding/passing.json examples/merchant-onboarding/candidate-fixture.json
```

From the Clearship checkout, a new consumer can copy the visible and hidden
paths while preserving their layout:

```sh
mkdir -p /path/to/consumer/.github/workflows /path/to/consumer/examples
cp examples/consumers/github/.github/workflows/*.yml /path/to/consumer/.github/workflows/
cp -R examples/merchant-onboarding /path/to/consumer/examples/
```

The Action is released as [v0.7.0](https://github.com/pyaichatbot/clearship/releases/tag/v0.7.0);
pin the full commit SHA that tag points to (`git ls-remote https://github.com/pyaichatbot/clearship refs/tags/v0.7.0`). Keep the publishing workflow on the repository's protected default branch.
Never check out or execute pull-request code in the
`workflow_run` job. The consuming repository controls the upstream gate
workflow. Protect that configuration and the policy for central enforcement.

After maintainer publication, pin the Action to a full commit SHA. The
immutable `pyaichatbot/clearship@v0.7.0` tag is the second option. The rolling
`pyaichatbot/clearship@v0` tag is a convenience only and is not recommended.

The `token` input defaults to `GITHUB_TOKEN`. The publisher updates only a
comment posted by `github-actions[bot]`, so a different token posts under a
separate identity and is not matched on later runs.

For an existing workflow, preserve your evaluator and add the gate after it.
Use the exact source or merge-result revision that was evaluated. Require the
`clearship-gate` check from GitHub Actions through repository rules. The UI
shows it as "Clearship Gate / clearship-gate", and it appears in the rule
picker only after the gate has run once on a pull request. Then verify a
block, a pass, a missing report, and a superseded pull request on a real
repository. Treat the comment as reviewer information. Merge queue support
needs a separate `merge_group` path and live verification.

The publisher fails closed if the upstream run has no pull-request association
or has an ambiguous association. GitHub omits the pull-request association
for fork PRs, so the reference publisher skips them and fork PRs get no
comment; the gate status still applies. Merge-queue support is unverified.

Provider references: [GitHub `workflow_run` event and artifact access](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows),
[workflow permissions](https://docs.github.com/en/actions/security-for-github-actions/security-guides/automatic-token-authentication),
[required status checks](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks).

## GitLab CI component

The reusable component lives at
[`templates/clearship-check/template.yml`](../templates/clearship-check/template.yml).
GitLab component includes must refer to a component on the same instance. The
[reference consumer](../examples/consumers/gitlab/.gitlab-ci.yml)
uses `$CI_SERVER_FQDN`, admits direct merge-request pipelines only, and
generates fixture evidence for the checked-out pipeline SHA. In merged-results
pipelines `CI_COMMIT_SHA` is the merge-result commit, and the producer and the
checker both bind that same SHA. The policy and
fixture are repository-owned, so this sample does not provide a protected
policy boundary. Replace `examples/merchant-onboarding/candidate-fixture.json`
with the contents of `blocked.json` to replay a block, then restore it to
replay a pass. Set the ordinary `CLEARSHIP_WHEEL_PATH` CI variable to the path
of a reviewed wheel available in the job container from a runner mount or
upstream artifact. The component installs it using `--no-index --no-deps`.
For a runner mount with the Docker executor, add the wheel directory to the
runner's `config.toml`, for example
`volumes = ["/srv/clearship/wheel:/opt/clearship:ro"]` under
`[runners.docker]`, and set `CLEARSHIP_WHEEL_PATH` to
`/opt/clearship/clearship-0.7.0-py3-none-any.whl`.
Optional inputs `baseline_path`, `held_out_path`, `human_baseline_path`, `approved_policy_path` and
`policy_approval_path` map to the CLI flags of the same names; an empty value
leaves the flag out. Set `report_only: true` to report a block without failing
the job while you tune the policy; an execution error still fails it.
Copy the component consumer and fixture layout into a new project like this:

```sh
cp examples/consumers/gitlab/.gitlab-ci.yml /path/to/consumer/.gitlab-ci.yml
mkdir -p /path/to/consumer/examples
cp -R examples/merchant-onboarding /path/to/consumer/examples/
```

Replace `<namespace>` with the component project's namespace and
`<protected-ref>` with a reviewed immutable tag or commit. Configure the
component image for an available, digest-pinned Python image if the default
image is not available on your instance. Existing users of
[`gitlab/clearship.yml`](../gitlab/clearship.yml)
can keep their current `include` and `.clearship-check` extension; adopting
the component is an opt-in migration.

This sample is for a same-project MR pipeline. A component include alone does
not protect the caller's `.gitlab-ci.yml`, policy, or evidence producer from
edits in the MR. Provide those inputs through a trusted project or centrally
managed pipeline before enabling central enforcement. Verify **Pipelines must
succeed**, the expected MR pipeline mode, and native approval behavior on your
installed GitLab tier.

Provider references: [CI/CD components](https://docs.gitlab.com/ci/components/),
[merge-request pipelines](https://docs.gitlab.com/ci/pipelines/merge_request_pipelines/),
[merge-request approvals](https://docs.gitlab.com/user/project/merge_requests/approvals/).

## Trusted recipes for the moving bar and held-out suite (v0.4)

The guard only works when the pull request cannot supply its own approved
policy, approval, or held-out evidence.

1. **Approved policy.** Read it from the target branch, not the change. On
   GitHub, check out the pull-request base SHA into a separate path and pass
   `approved-policy: base/agent-release.toml`; pass the head copy as `policy`.
   On GitLab, fetch `$CI_MERGE_REQUEST_TARGET_BRANCH_SHA` into a separate path
   and set `approved_policy_path`. The default slim Python image has no `git`;
   use an image with `git`, or read the file from storage the MR cannot write,
   such as a read-only runner mount.
2. **Approval.** Produce `approval.json` in a job that runs only after a
   protected approval: a GitHub environment with required reviewers, or a
   GitLab protected environment or manual job limited to release owners. Write
   `sha256sum agent-release.toml`, the approver's identifier and
   `"schema_version": 1`, and pass the file as an artifact to the gate.
3. **Held-out evidence.** Run the held-out suite in a separate job whose data
   and credentials the tuning team cannot read or change, and set
   `evaluator` in `[held_out]` to that job's identifier. Pass its evidence as
   an artifact to the gate.

### Platform capability matrix

Each entry names the platform feature the recipe relies on. The rows marked
in [Live validation](#live-validation-2026-12-09) ran end to end; the others
still need validation on your tier before you make the gate required.

| Capability | GitHub Free (public) | GitHub Team/Enterprise | GitLab Free | GitLab Premium/Ultimate |
| --- | --- | --- | --- | --- |
| Required status check for the gate | Rulesets | Rulesets | Protected branches with "pipelines must succeed" | Same |
| Read approved policy from the target revision | Base SHA checkout | Same | Target branch SHA in MR pipelines | Same |
| Protected approval for `policy-approval` | Environment reviewers (public repos) | Environment reviewers | Manual job on a protected branch | Protected environments with approval rules |
| Separate held-out producer | Separate job and secrets | Same, plus environment secrets | Separate job, protected variables | Same |
| Merge queue or train support | `merge_group` path, unverified | Same | Not applicable | Merge trains, unverified |

### Live validation (2026-12-09)

Run on a public GitHub repository (Free, ruleset requiring the gate) and a
self-managed GitLab CE 19.6 instance, with v0.6 and the same policy and
fixtures on both. Results were identical on the two platforms.

| Change in the pull or merge request | Gate | Rule |
| --- | --- | --- |
| Agent change with re-run shadow evidence | pass (0) | all |
| Policy loosened (`min_pass_percent` 80 → 70) | block (1) | `policy_change` |
| Evidence file deleted | error (2) | missing evidence |
| Agent changed after the evaluation ran | error (2) | candidate mismatch |
| Offline evidence where `required_stage = "shadow"` | block (1) | `required_stage` |
| Slower, and trails the current process | block (1) | `budget:p95_latency_ms`, `human_baseline` |
| Gate config edited to drop the approved policy, policy loosened | **pass (0)** | none |

Promotion by digest: the approved digest deployed; a replacement digest
failed with `artifact` and a different model with `model_id`, and neither
reached the deploy step. A dispatch from a non-default branch was skipped.

The last gate row is the limit of this setup, not a Clearship bug. When the
change can edit the gate's own configuration, it can remove
`approved-policy` and pass. GitHub runs `pull_request` workflows from the
pull request, and blocks `pull_request_target` on public repositories unless
an Actions policy allows it. GitLab MR pipelines use the source branch's
`.gitlab-ci.yml`. Close it before you rely on the moving-bar guard:

- **GitHub.** Run the gate from the base branch (`pull_request_target` with an
  Actions policy that allows it, or an organization required workflow), or
  require code-owner review for `.github/workflows/` and the policy file.
- **GitLab.** Use a pipeline execution policy or compliance pipeline
  (Ultimate), or require code-owner approval for `.gitlab-ci.yml` and the
  policy file (Premium).

The demo's evidence came from files committed in the change, and the held-out
job stamped a stored result. In production, produce both in trusted jobs.

## Promote by digest (v0.6)

Build once, record the release in a manifest, then promote that exact digest.
The promotion job verifies the manifest against the digest and model ID it is
about to deploy, so a replacement artifact, edited prompt or tool
configuration, or swapped model fails before deployment (exit 1).

- **GitHub.** The `pyaichatbot/clearship/promote` Action runs
  `manifest verify` with the bundled CLI and fails the step on any mismatch.
  Inputs: `manifest`, `root` (default `.`), `artifact-digest`, `model-id`
  (required), `python`. Outputs: `verified` and `result` (path to the JSON
  result). The [promote workflow](../examples/consumers/github/.github/workflows/clearship-promote.yml)
  runs it on manual dispatch from the protected default branch behind a
  `production` environment, then deploys the same digest. The Action
  self-test builds a manifest, promotes the approved digest, and confirms a
  replacement digest fails with `artifact`.
- **GitLab.** The [`clearship-promote` component](../templates/clearship-promote/template.yml)
  runs manually on the default branch in a protected environment. It
  installs the trusted wheel offline, verifies the manifest against
  `$ARTIFACT_DIGEST` and `$PRODUCTION_MODEL_ID`, and runs your
  `deploy_command` only after verification passes, with the digest in
  `$CLEARSHIP_ARTIFACT_DIGEST`.

```yaml
include:
  - component: $CI_SERVER_FQDN/<namespace>/clearship/clearship-promote@<protected-ref>
    inputs:
      wheel_path: $CLEARSHIP_WHEEL_PATH
      deploy_command: ./scripts/deploy "$CLEARSHIP_ARTIFACT_DIGEST"
      needs: [fetch-release-bundle]
```

Put `required_stage = "shadow"` in the production policy, so a release built
only on offline evidence cannot get a passing report to put in its manifest.
Fetching the release bundle and the deploy command are yours. The verify step
ran live on both platforms (see above); a real deployment target is still
unvalidated.

## Migration boundaries

| Current setup | v0.2 path | Compatibility boundary |
| --- | --- | --- |
| Local CLI or existing CI job | Keep calling `clearship check` with your current inputs. | v1 policy/evidence and exit codes remain unchanged. |
| GitLab `gitlab/clearship.yml` starter | Continue including and extending `.clearship-check`, or opt into the component. | Starter path and job name remain available. |
| GitHub check job | Add the publisher only if a reviewer comment is useful. | The gate job remains the required status. The comment is informational. |
| Public package installation | `python -m pip install clearship==0.7.0`, pinned to the exact version. | Published on PyPI as 0.7.0. The Action is on the GitHub Marketplace. |

## Move from report to enforcement

| Adoption level | Required setup |
| --- | --- |
| Report | Run inside the existing job. Keep JSON and Markdown in CI artifacts. |
| Repository gate | Require the job through project merge settings and protect the target branch. Validate blocked, missing, and superseded results on the provider. |
| Centrally enforced gate | Source the gate definition, policy, producer configuration, and trusted Clearship wheel from protected or centrally managed control. Restrict status publishing and deployment credentials to trusted jobs, and test changed workflows and fork-originated contributions. |

Reading a protected policy alone leaves the workflow and producer trust
decisions open. Platform and tier capabilities govern centrally enforced
workflows and required reviews.
