# Clearship

[Documentation](https://pyaichatbot.github.io/clearship/) · [GitHub Marketplace](https://github.com/marketplace/actions/clearship-release-gate) · [PyPI](https://pypi.org/project/clearship/)

Put the decision to ship an agent change in your existing CI. Clearship checks
eval results against a policy and reports the exact cases that block a release.

In the fictional merchant-onboarding demo, **49 of 50 cases passed (98%)**, but
the agent advanced an application with a missing identity document. Clearship
blocks the change because the policy marks that case critical.

## Try it offline

From a checkout with Python 3.11 or later, run the two commands below. The first
prints `"decision": "block"` and exits 1. The second prints
`"decision": "pass"` and exits 0. Neither needs dependencies, credentials, or
network access.

```sh
PYTHONPATH=src python3 -m clearship check \
  --policy examples/merchant-onboarding/agent-release.toml \
  --evidence examples/merchant-onboarding/blocked.json --candidate mock-blocked

PYTHONPATH=src python3 -m clearship check \
  --policy examples/merchant-onboarding/agent-release.toml \
  --evidence examples/merchant-onboarding/passing.json --candidate mock-passing
```

Install the CLI with `python -m pip install clearship==0.6.0` in a virtual
environment. For a new project, copy the example policy and assign
case IDs meaningful to your workflow. For an existing project, export your
current eval results as [Clearship evidence](https://pyaichatbot.github.io/clearship/contracts/).

## Use it in CI

On GitHub Actions, add one step after your evaluator:

```yaml
- uses: pyaichatbot/clearship@<full-commit-sha>  # pin a reviewed commit
  with:
    policy: agent-release.toml       # read it from a protected revision
    evidence: evidence.json          # your evaluator's results
```

The step fails the job on a block, writes the decision to the job summary, and
uploads the JSON report so the optional
[publisher](https://pyaichatbot.github.io/clearship/integration/#github-actions) can comment on the pull request.
It needs only Python 3.11 or later on the runner and installs nothing.
See a [blocked PR](https://github.com/pyaichatbot/clearship-demo/pull/1) and a
[passing PR](https://github.com/pyaichatbot/clearship-demo/pull/2).

Elsewhere, run the CLI after your evaluator. Start with `--report-only` to see decisions
on real changes, then enable enforcement where the gate and its inputs are
controlled by the appropriate maintainers.

| Team | First integration |
| --- | --- |
| Individual | Copy [`starter.toml`](examples/policies/starter.toml), convert your results with `clearship adapt`, run with `--report-only`. |
| Startup | Copy [`team.toml`](examples/policies/team.toml) and add a GitHub Actions or GitLab CI step after evals. |
| Enterprise | Start from [`enterprise.toml`](examples/policies/enterprise.toml); run the gate from a controlled workflow with trusted evidence producers and promote by digest. |

Read the [integration guide](https://pyaichatbot.github.io/clearship/integration/), [architecture](https://pyaichatbot.github.io/clearship/architecture/),
[roadmap to v1.0](https://pyaichatbot.github.io/clearship/roadmap/), and [release checklist](https://pyaichatbot.github.io/clearship/releasing/).
v0.6.0 is released, on [PyPI](https://pypi.org/project/clearship/) and listed on the
[GitHub Marketplace](https://github.com/marketplace/actions/clearship-release-gate).
It adds evidence schema v2, adapters for promptfoo, Inspect AI and DeepEval,
the moving-bar guard, held-out suites, release manifests, shadow evidence,
budgets and the promotion recipe.
The gate has blocked and passed real changes on
[GitHub](https://github.com/pyaichatbot/clearship-demo/pulls) and on a
self-managed GitLab CE 19.6.3 instance. Enterprise GitLab tiers and
merged-results pipelines are not yet verified.

Run the tests with `PYTHONPATH=src python3 -m unittest discover -s tests -v`.
Preview the documentation site with `pip install -r docs/requirements.txt` and
`./scripts/build-docs.sh serve`.

Inspired by Anthropic's account of how its forward-deployed engineers take agents
from acceptance criteria through evaluation and go-live review. [Read the article](https://claude.com/resources/articles/how-anthropics-engineers-turn-ideas-into-ai-agents).
Clearship owns one thread through that process: it keeps the agreed
acceptance criteria fixed from the first eval to sign-off. See
[which steps it covers](https://pyaichatbot.github.io/clearship/article-coverage/).

[Apache 2.0](https://github.com/pyaichatbot/clearship/blob/main/LICENSE)

## Contributing

Read the [delivery and maintenance workflow](https://pyaichatbot.github.io/clearship/delivery-workflow/) and the
[repository contributor instructions](https://github.com/pyaichatbot/clearship/blob/main/AGENTS.md) for design, implementation,
verification, and release practices. See [operations](https://pyaichatbot.github.io/clearship/operations/) for
error handling and the planned OpenTelemetry integration.

### Codex and Claude Code

Open either tool from the project root. Codex reads `AGENTS.md`; Claude Code
loads the same instructions through `CLAUDE.md`. Both use the linked
`skills/<name>/SKILL.md` files as their task workflows. To invoke one
explicitly, name its path in the task. No plugins, hooks, or tool-specific
copies of the skills are needed.

A read-only setup check for either tool:

> Read the repository instructions. Identify the skill for a GitLab candidate
> revision mismatch, then give the first diagnostic step without editing files.
