# How Clearship maps to the FDE process

Anthropic's forward deployed engineering team describes 5 phases and 13 steps
for taking one agent from idea to production
([article](https://claude.com/resources/articles/how-anthropics-engineers-turn-ideas-into-ai-agents)).
Clearship does not try to run that whole process. It owns one thread through
it: **the acceptance criteria agreed in step 5 become a versioned policy, and
every later step that produces evidence is checked against that same policy.**
The article names "a bar that keeps moving" as a common reason go-live slips.
Clearship exists to keep the bar fixed and visible.

## Coverage by step

| Phase | Step | Clearship role | Status |
| --- | --- | --- | --- |
| Prioritize | 1. Prioritize the use case | Out of scope. | Non-goal |
| Discover and design | 2. Discover (SMEs, baseline metrics, ARD) | Out of scope. Baseline metrics feed step 10 comparisons. | Non-goal |
| | 3. Design architecture | Out of scope. | Non-goal |
| | 4. Design platform (MCP servers, runtime) | Out of scope. | Non-goal |
| | 5. Acceptance criteria | `agent-release.toml` is the written criteria: accuracy target, critical errors, and later error-cost tiers, slices, and cost and latency budgets. Policy changes are detected and need named approval. | v0.1 partial, completed in v0.3–v0.4 |
| Build and prove | 6. Prototype | Out of scope. | Non-goal |
| | 7. Create evals (golden set) | Validates evidence against a locked, versioned case manifest, a held-out suite, and production-proportion slices. Does not run graders. | v0.1 partial, completed in v0.3 |
| | 8. Hillclimb | Report-only mode gives a per-change decision and a diff against the last approved baseline. Multi-trial evidence exposes flaky cases. | v0.3 |
| | 9. Set up prod | Out of scope. Deployment identity is recorded in the release manifest. | v0.5 |
| | 10. Shadow mode | Shadow results enter as evidence with `stage = "shadow"`, graded on the same rubric as the current process. Policy can require shadow evidence and a minimum comparison against the human baseline before promotion. | v0.6 |
| Go live | 11. Sign-off | The release manifest names one decision owner, the operating owners, and a specific rollback trigger, and binds them to the evidence digests. Promotion blocks when any is missing. | v0.5–v0.6 |
| Sustain | 12. Roll out | Out of scope. The manifest records the rollout mode and initial human review level. | Recorded only |
| | 13. Maintain | The same gate runs on every change, including model upgrades and prompt or tool changes. New production errors flow back into the golden set as new dataset versions. | v0.2 onward |

## Article pitfalls the gate catches

| Pitfall in the article | Check |
| --- | --- |
| Moving acceptance bars | Policy digest and threshold diff against the last approved policy. A loosened threshold in the same change as the agent blocks until a named approver accepts it. |
| Synthetic or historical-only eval data | Evidence declares a `source` per suite (`production-snapshot`, `synthetic`, `shadow`). Policy can require a minimum share from production snapshots. |
| Tuning to the eval set instead of the task | A held-out suite produced by a protected job, reported separately, with its own threshold. A large gap between dev and held-out pass rates is flagged. |
| Unclear decision ownership | One named decision owner in the release manifest. |
| Late security review | Out of scope for the gate. The manifest can record the review reference as a required field. |
| Building agents for deterministic work | Out of scope. |

## What stays outside

Use case prioritization, the agent requirement document, prototyping, MCP and
runtime platform design, graders, and rollout control belong to the adopter's
own tools. Clearship reads their outputs as evidence. That keeps the project
small enough to be trusted as a gate, which is the property that makes it
useful.
