# Integrate Clearship

## Start with your existing evaluator

1. Run evals on a known revision and export the result to
   [the evidence format](contracts.md). Get `candidate` from the evaluated
   checkout, and supply the expected revision separately from CI context.
2. Check in an `agent-release.toml` policy and install Clearship from a trusted
   wheel or a pinned source checkout. Use `--report-only` during calibration.
   Pin the exact release you install, for example `clearship==0.1.0`.
3. Run one expected failure and one expected pass. Enable a merge requirement
   only after testing which actual PR or MR state each job outcome produces.

For a new project, begin with a handful of human-labeled critical cases, give
them stable IDs, and have the project's test harness emit the same JSON.
Keep sensitive payloads out of the evidence and reports.

## GitHub Actions

Add these steps after the evaluator and a step that installs your trusted
Clearship build. The snippet assumes the job tests the default PR merge
checkout. If you explicitly check out the head commit, use that exact SHA for
the evaluator and expected candidate instead.

```yaml
- name: Check release evidence
  run: >-
    clearship check
    --policy agent-release.toml
    --evidence evidence.json
    --candidate "$GITHUB_SHA"
    --report clearship-report.json
    --markdown clearship-report.md
- name: Show decision
  if: always()
  run: |
    if test -f clearship-report.md; then
      cat clearship-report.md >> "$GITHUB_STEP_SUMMARY"
    fi
```

Start in an existing workflow. For a required check, give the gate job a stable
name and verify that the ruleset really blocks an invalid candidate, including
when an upstream eval job fails. A job skipped by a conditional can satisfy a
required check. Merge queue support needs an explicit `merge_group` path.

## GitLab CI

Copy the [starter job](../gitlab/clearship.yml) into your project. Include it
from `.gitlab-ci.yml` and extend `.clearship-check` in the MR pipeline.
Set its stage after the eval job and download the trusted wheel and evidence as
artifacts using your existing pipeline conventions. Set `CLEARSHIP_WHEEL`
to the local wheel path. For example, an installation can extend it like this:

```yaml
include:
  - local: gitlab/clearship.yml

clearship:
  extends: .clearship-check
  stage: verify
  needs:
    - job: evaluate-agent
      artifacts: true
    - job: prepare-tooling
      artifacts: true
  variables:
    CLEARSHIP_WHEEL: tooling/clearship-0.1.0-py3-none-any.whl
  rules:
    - if: '$CI_PIPELINE_SOURCE == "merge_request_event"'
```

The example assumes you provide the named jobs and declare the `verify` stage.
Use the actual evaluated pipeline revision. Test **Pipelines must succeed**
with the MR pipeline configuration you deploy. Native required MR approvals
depend on the GitLab tier.

## Move from report to enforcement

| Adoption level | Required setup |
| --- | --- |
| Report | Run inside the existing job. Keep JSON and Markdown in CI artifacts. |
| Repository gate | Require the job through project merge settings and protect the target branch. Validate behavior for a blocked, missing, and superseded result. |
| Centrally enforced gate | Source the gate definition, policy, and producer configuration from protected or centrally managed control. Restrict status publishing and deployment credentials to trusted jobs, and test changed workflows and fork-originated contributions. |

Reading a protected policy alone leaves the workflow and producer trust
decisions open. The starter snippets are repository-owned examples. Platform
and tier capabilities govern centrally enforced workflows and required reviews.

Provider references: [GitHub required checks](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks),
[GitLab MR pipelines](https://docs.gitlab.com/ci/pipelines/mr_pipeline_troubleshooting/),
[GitLab MR approvals](https://docs.gitlab.com/user/project/merge_requests/approvals/).
