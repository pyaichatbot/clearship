# Roadmap to v1.0

[Interactive roadmap from v0.1 to v1.0](../.archify/workflow-clearship-roadmap-20261209-071800/clearship-roadmap.html) · [Editable diagram source](../.archify/workflow-clearship-roadmap-20261209-071800/candidate.json)

The public product is an evidence-backed release gate that fits existing CI.
It holds the acceptance criteria from step 5 of the
[FDE process](article-coverage.md) fixed from first eval to go-live sign-off.
Keep each milestone small enough to validate on GitHub and GitLab against
actual merge or deployment behavior.

| Internal version | Deliverable | Exit criterion |
| --- | --- | --- |
| v0.1 | Policy engine, CLI, generic JSON evidence, reports, offline demo. | A fresh checkout replays pass and block. Invalid or stale evidence produces an error. |
| v0.2 | A one-step GitHub Action gate (`uses: pyaichatbot/clearship@<sha>`) with an optional PR-comment publisher (`pyaichatbot/clearship/publish`), a GitLab CI component, and a reference repo on each provider. | One independent install per provider demonstrates a blocked and passing change. The Action is listed on the GitHub Marketplace. |
| v0.3 | **Evidence schema v2** (see [contracts](contracts.md#schema-v2-v03)): multiple trials per case, severity tiers weighted by error cost, slice tags with per-slice thresholds, a locked case manifest digest, and an optional `metadata` object for rationale and grader detail. **Baseline diff**: newly failing and newly passing cases against the last approved evidence. Adapters for promptfoo, Inspect AI and DeepEval, and a generic row adapter for other tools' JSON, JSONL or CSV exports (`clearship adapt`). `clearship doctor` installation and input diagnostics, and actionable adapter errors. | An existing eval pipeline reaches its first decision in 15 minutes of setup, excluding eval runtime and admin approval. Dropping a case from a locked set, a flaky critical case, and a failing minority slice each block in fixtures. v1 evidence still checks unchanged. |
| v0.4 | **Moving-bar guard**: compare the candidate policy to the last approved policy and block a loosened threshold or a removed critical case until a named approver accepts it. **Held-out suite** with its own threshold, produced by a protected job, and a dev versus held-out gap warning. Trusted workflow recipes and a tested platform/tier capability matrix. | Real repositories demonstrate enforcement with missing results, changed revisions, workflow edits, and a policy loosened in the same change as the agent. Test queue or train support where claimed. |
| v0.5 | Immutable release manifest for artifact, behavior configuration (prompt, tools, skills, model ID), policy, and evidence. It also names one decision owner, the operating owners (tech lead and SME lead), a specific rollback trigger, and the rollout mode. | Verification catches a changed artifact, prompt bundle, tool configuration, or model ID. A manifest without a decision owner or rollback trigger fails verification. |
| v0.6 | A protected promotion recipe on each platform. **Shadow evidence**: results with `stage = "shadow"`, graded on the same rubric as the current process, with optional cost and latency budgets and a comparison against the human baseline. Policy can require shadow evidence before production promotion. | An approved artifact promotes by digest on both platforms. A replacement artifact is rejected. A candidate with offline evidence only is refused production promotion when the policy requires shadow evidence. |
| v0.7–v0.8 | Close pilot feedback. Improve installation and artifact retention guidance and add only the adapters adopters use. Document the loop that turns shadow and production errors into a new dataset version. | Two external teams use the gate for a second change, one of them a model upgrade. |
| v0.9 | Release candidate with a compatibility policy, conformance fixtures, complete install guides, and an upgrade rehearsal. | An adopter can upgrade and reproduce earlier decisions from retained input snapshots. |
| v1.0 | Stable CLI and evidence contracts, supported GitHub and GitLab integrations, and protected deployment reference workflows. | Each provider has a verified merge block and artifact swap rejection. One operator can trace a deployment back to its policy, evidence, approval, decision owner, and rollback trigger. |

## Cross-cutting engineering work

Use the [delivery loops](delivery-workflow.md) and repository skills from
v0.1 onward. Carry error classification and actionable diagnostics into the
first affected integration. Add opt-in OpenTelemetry when a pilot needs
cross-system correlation. Keep telemetry availability outside the policy and
promotion path. See the [operations design](operations.md) for the initial
signals and verification requirements.

Every schema addition stays optional for existing policies, so a v1 policy and
v1 evidence keep producing the same decision. Rules stay deterministic: trials,
weights, slices, and budgets are counted and compared, never estimated.

## Beyond the initial release

Keep a self-hosted release registry, dashboard, shadow *execution*, custom
approval service, and rollout automation outside the v1.0 critical path.
Shadow *results* are evidence from v0.6. Consider the rest when repeat users
show a concrete workflow their tools cannot handle. Prioritize durable release
history and cross-run authorization if existing CI and artifact stores leave a
gap. Sampled production QA, drift alerts, and cost alerts belong to the
adopter's monitoring. Clearship consumes their results as new evidence.

## OSS launch

- **Name.** Clearship was chosen because it is free on PyPI and npm and almost
  unused on GitHub. Reserve it on PyPI, GitHub, and the Marketplace before v0.2.
- **Lead with the failure.** Put the 49 of 50 demo, an animated terminal
  recording, and a blocked PR and MR at the top of the README once both live
  examples exist. Link the [article coverage map](article-coverage.md) so
  readers see which part of the FDE process the tool owns.
- **Make adoption one line.** The GitHub Action and eval-tool adapters are the
  main install paths. Track repeat installations and contributors alongside
  stars. Aim for five minutes to replay the demo and 15 minutes to integrate an
  existing evaluator.
