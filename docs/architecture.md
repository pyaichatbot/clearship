# Clearship architecture

[Interactive v1.0 target architecture](../.archify/architecture-clearship-architecture-20261209-071800/clearship-architecture.html) · [Editable diagram source](../.archify/architecture-clearship-architecture-20261209-071800/candidate.json)

Clearship turns existing eval evidence into a deterministic release
decision. A local CLI and thin GitHub and GitLab integrations carry the
product through v1.0. Teams keep their evaluators, review workflow, artifact
store, and deployment system.

## Layers and dependency direction

| Layer | Owns | Dependency direction |
| --- | --- | --- |
| Domain | Validated policy and evidence values, rule evaluation, decision and reason codes | Pure Python. Accept explicit inputs such as evaluation time when needed. |
| Application | Whole operations such as checking a candidate or verifying a promotion manifest | Calls the domain. Coordinates loading, checking, and output through explicit arguments and focused collaborators. |
| I/O and provider adapters | Files, parsing and serialization, evidence import, provider revision and artifact mapping | Translate external data at the boundary. Platform details stay here. |
| Entry points and telemetry | CLI arguments, exit codes, CI jobs, optional telemetry configuration | Compose the operation and side effects. Future service entry points can reuse the application layer. |

```mermaid
flowchart TD
    A["CLI and CI entry points"] --> B["Application operations"]
    B --> C["Domain policy and decisions"]
    A --> D["File, provider, and telemetry adapters"]
    D --> C
```

Adapters may translate into domain input types. Application operations may
accept a callable or narrow protocol for effects when justified. Keep concrete
adapter creation in the CLI or service entry point. A direct function call
is the default within a layer.

### Apply SOLID through concrete checks

| Principle | Design rule |
| --- | --- |
| Single responsibility | Rule code answers policy questions. Parsing, formatting, telemetry, and provider publication live at their boundaries. A small module may contain closely related responsibilities until a real split earns its cost. |
| Open/closed | Add an evaluator or provider by mapping it to the shared contract. Add a rule directly to the existing evaluator while the rule set is small. |
| Liskov substitution | Equivalent normalized inputs produce equivalent decisions across adapters. Verify this with shared fixtures and explicit error semantics. |
| Interface segregation | Keep interfaces as small as the caller's needs. A consumer that reads evidence has no reason to depend on status publication. |
| Dependency inversion | The core depends on values and stable operations. If two implementations or a hard-to-test external effect justify a seam, inject that dependency at the entry point. |

Use an adapter for external formats or providers, a pure function for rules,
and an explicit composition point to wire effects. Use a Strategy only after
multiple supported algorithms need interchangeable behavior. Introduce a
repository abstraction when persistent queries become real requirements.
Favor composition, plain functions, validated dataclasses, and typed public
boundaries. Choose a small refactor when it materially reduces risk in the
current change. A folder or pattern by itself is rarely useful.

## Repository layout by milestone

| Milestone | Existing or added layout | What earns the addition |
| --- | --- | --- |
| **v0.1 today** | `src/clearship/policy.py`, `cli.py`, `tests/`, `examples/merchant-onboarding/`, `docs/`, `skills/` | Keep the package flat. The domain and CLI already have distinct entry points. Policy is TOML and evidence and reports are JSON. |
| **v0.2–0.4 integration** | Existing `.github/workflows/` and `gitlab/` remain the CI entry points. Add modules such as `check.py`, `reports.py`, or `adapters/` only when a second caller, format, or platform-specific behavior needs a seam. | CI templates share the CLI. Add shared fixtures under `tests/fixtures/` when contract cases are reused. Put live provider acceptance recipes with the integration docs. |
| **v0.5–0.6 promotion** | Add a release manifest domain module and promotion operation when first implemented. Add provider-specific reference workflows alongside existing templates. | Build once, verify the exact manifest, and promote the same artifact by digest. |
| **v0.7–v1.0 stabilization** | Grow focused contract and provider tests. Add telemetry integration when there is a concrete consumer and a testable signal. | Keep one Python distribution. Use a separate CLI entry point only if a new public operation needs one. |
| **Conditional after pilots** | A service entry point, storage adapters and migrations, and a worker if needed. | Shared history or cross-run approval and revocation must exceed existing CI and artifact-store capabilities. A dashboard or rollout controller requires its own use case. |

Names for future modules illustrate ownership. Create each only with the
feature it serves. The [roadmap](roadmap.md) defines milestones and exit
criteria. The [integration guide](integration.md) defines installation paths.

## Decision rules and where they come from

The policy is the written acceptance criteria from step 5 of the
[FDE process](article-coverage.md). Every rule is a deterministic count or
comparison over normalized evidence.

| Rule | Article source | Milestone |
| --- | --- | --- |
| Minimum cases and pass rate | Accuracy targets | v0.1 |
| Critical case coverage and failures | Critical errors | v0.1 |
| Locked case manifest | Version and lock the golden set | v0.3 |
| Trial consistency and flaky-case report | Run the full set with several trials | v0.3 |
| Severity tiers | Graders weighted by error cost | v0.3 |
| Slice thresholds | Match production proportions | v0.3 |
| Baseline diff | Regression evals on every change, including model upgrades | v0.3 |
| Policy-change guard | A bar that keeps moving delays go-live | v0.4 |
| Held-out suite and gap warning | Keep a held-out set; avoid tuning to the eval set | v0.4 |
| Decision owner and rollback trigger in the manifest | Sign-off failures: no single owner, operations not ready | v0.5 |
| Required shadow stage, budgets, and human-baseline comparison | Shadow mode on the same rubric, cost and latency | v0.6 |

Rules that need history, the baseline diff and the policy-change guard, take
the last approved report as an explicit input. The domain stays pure and the
CLI or CI adapter decides where that report comes from.

The v0.3 domain accepts schema v1 unchanged and adds schema v2 values for
trials, severity tiers, slices, and case-set locks. Policy owns severity
weights and thresholds. Evidence labels must be assigned by a trusted
evaluator or protected producer; parsing evidence does not establish
authenticity. Case IDs are sorted and serialized as compact JSON before
SHA-256 hashing. The optional baseline report is loaded at the CLI boundary;
the comparison itself uses only case IDs and prior/current failed-case lists.
Metadata and metrics are preserved/accepted at the boundary but never drive
policy rules in v0.3.

## Identity and trust boundaries

- **Source identity** includes provider and repository, change number, source
  and target revisions, and the revision actually evaluated. Queues and trains
  can evaluate a synthetic merged revision.
- **Evidence identity** includes expected candidate, policy and evidence digests,
  dataset and evaluator versions, and trusted producer or CI-run identity when
  enforcement requires it. From schema v2 it also includes the locked case
  manifest digest, the evidence stage (`offline` or `shadow`), the data source,
  and the trial count. A held-out suite has its own producer identity so the
  team tuning the agent cannot also produce its held-out results. The current CLI checks identity labels and records
  content digests. Producer authenticity comes from trusted CI configuration.
- **Deployment identity** will include immutable artifact and resolved behavior
  configuration digests (prompt, tools, skills, and model ID), policy and
  evidence references, target environment, run identity, one named decision
  owner, the operating owners, and a specific rollback trigger. Bind native approval to that manifest before claiming exact
  release authorization. Treat mutable aliases as unresolved when immutable
  identity is required.

Read enforced policy from a protected source. Place the gate and trusted
producer configuration under equivalent control. Start production promotion
inside one protected CI run. Expose the manifest digest to reviewers, verify it
in the deployment job, and record the digest actually deployed. Require an
adopter's authorization system or durable service before promising cross-run
revocation. Keep release decisions as artifacts independently of telemetry.

### v0.2 provider boundaries

The GitHub reference splits evaluation and publication. The `pull_request`
gate uses read-only repository contents, reads policy from the PR base SHA,
and binds evidence to the evaluated PR head SHA. It uploads a JSON decision
artifact. A separate `workflow_run` publisher runs from the protected default
branch with Actions read and pull-request write permission. It validates the
upstream run, artifact, decision, and current PR head before updating a bot
comment. The publisher does not turn the comment into a required check.
Missing or ambiguous PR association fails closed. Protect the upstream
workflow and policy before relying on the example for enforcement.

The GitLab component is included from the same GitLab instance and consumes
artifacts named by the caller. The caller supplies a locally available trusted
wheel and declares its artifact dependencies. The component runs the CLI and
retains JSON and Markdown reports. It does not publish merge-request status or
protect caller-owned policy and pipeline configuration. A component include
alone is not a central trust boundary. Fork and merge-queue behavior remain
unverified provider paths.

## Reliability and verification

Publish a decision only for the checked revision. Use run-scoped outputs and
make repeated use of the same inputs reproducible. When remote publication is
implemented, use idempotent updates, bounded timeouts, and checks for superseded
revisions. Confirm the expected merge outcome with the actual provider before
claiming enforcement. See [observability and troubleshooting](operations.md)
for the error contract and diagnostic workflow.
