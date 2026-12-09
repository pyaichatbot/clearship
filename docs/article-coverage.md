# How Clearship maps to the FDE process

Anthropic's forward deployed engineering team describes 5 phases and 13 steps
for taking one agent from idea to production
([article](https://claude.com/resources/articles/how-anthropics-engineers-turn-ideas-into-ai-agents)).
Clearship does not try to run that whole process. It owns one thread through
it: **the acceptance criteria agreed in step 5 become a versioned policy, and
every later step that produces evidence is checked against that same policy.**
The article names "a bar that keeps moving" as a common reason go-live slips.
Clearship exists to keep the bar fixed and visible.

<iframe src="../.archify/workflow-fde-fixed-bar-20261209-133302/fde-fixed-bar.html" title="One fixed bar through the FDE process" width="100%" height="760" loading="lazy" style="border: 0;"></iframe>

[Open the interactive diagram](../.archify/workflow-fde-fixed-bar-20261209-133302/fde-fixed-bar.html) ·
[Diagram source](../.archify/workflow-fde-fixed-bar-20261209-133302/candidate.json)

## Steps Clearship checks

| Step | What Clearship does | Status |
| --- | --- | --- |
| 5. Acceptance criteria | `agent-release.toml` holds the bar: accuracy target and critical cases (v0.1); severity weights, slice thresholds, and a locked case set (v0.3). A loosened policy blocks until a named approver accepts it (v0.4); a held-out suite has its own threshold (v0.4). Cost and latency budgets and a comparison with the current process's results on the same cases (v0.6). | Available |
| 7. Create evals | Checks evidence against the locked case set and per-slice thresholds. Does not run graders. `clearship adapt` reads promptfoo and Inspect AI output. A held-out suite from a protected job has its own threshold. | Available in v0.3 and v0.4 |
| 8. Hillclimb | `--report-only` gives a decision per change. `--baseline` lists newly failing and newly passing cases. Multiple trials expose flaky cases; a flaky critical case blocks. | Available in v0.3 |
| 10. Shadow mode | Shadow results enter as evidence with `stage = "shadow"`, graded on the same rubric, and policy can require them before promotion. A promotion recipe deploys only the verified digest. | Available in v0.6 |
| 11. Sign-off | `clearship manifest` names one decision owner and a rollback trigger, bound to the artifact, behavior configuration and evidence digests. Verification fails when either is missing or a digest changed. | Available in v0.5 |
| 13. Maintain | The same gate runs on every change, including model, prompt, and tool changes. | Available since v0.2 |

Steps 1–4, 6, 9 and 12 (prioritizing, discovery, architecture and platform
design, prototyping, production setup, and rollout) stay in your own tools.
Clearship reads their outputs only as evidence.

## Pitfalls from the article

| Pitfall | Check | Status |
| --- | --- | --- |
| Moving acceptance bar | Every report records the policy digest; a locked case set blocks a dropped case. A loosened threshold blocks until a named approver accepts it. | Available in v0.4 |
| Tuning to the eval set | A held-out suite from a protected job, with its own threshold and a dev versus held-out gap warning. | Available in v0.4 |
| Unclear decision ownership | One named decision owner in the release manifest. | Available in v0.5 |
| Synthetic or historical-only data | Evidence declares a `source`; policy can require a minimum share from production snapshots. | Available in v0.6 |
