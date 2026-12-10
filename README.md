<h1 align="center">Clearship</h1>

<p align="center"><strong>A release gate for AI agents. Decide the bar first. Then it can't move.</strong></p>

<p align="center">
  <a href="https://pypi.org/project/clearship/"><img alt="PyPI version" src="https://img.shields.io/pypi/v/clearship"></a>
  <a href="https://github.com/pyaichatbot/clearship/actions/workflows/test.yml"><img alt="Tests" src="https://github.com/pyaichatbot/clearship/actions/workflows/test.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/pyaichatbot/clearship/blob/main/LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/github/license/pyaichatbot/clearship"></a>
  <a href="https://github.com/marketplace/actions/clearship-release-gate"><img alt="GitHub Marketplace" src="https://img.shields.io/badge/Marketplace-Clearship%20release%20gate-2ea44f?logo=github"></a>
</p>

<p align="center">
  <img alt="Clearship blocks a change where 49 of 50 evals pass but the one critical case fails, then passes once the case is fixed" src="https://raw.githubusercontent.com/pyaichatbot/clearship/main/docs/assets/clearship-hero.gif" width="960">
</p>

<p align="center">
  <a href="https://pyaichatbot.github.io/clearship/">Documentation</a> ·
  <a href="https://github.com/pyaichatbot/clearship-demo/pull/1">Blocked PR</a> ·
  <a href="https://github.com/pyaichatbot/clearship-demo/pull/2">Passing PR</a> ·
  <a href="https://github.com/pyaichatbot/clearship/releases/download/v0.6.0/clearship-launch-full-16x9.mp4">Full video (MP4)</a>
</p>

## Why

49 of 50 evals pass. That is 98%, and the agent still advances a merchant
application with a missing identity document.
Clearship blocks that change, because the policy you agreed on marks the case critical.

## Quickstart (60 seconds)

You need Python 3.11 or later. The check needs no credentials or network access.

1. Install the CLI:

    ```sh
    python -m pip install clearship
    ```

2. Download the demo policy and evidence (49 of 50, then 50 of 50):

    ```sh
    B=https://raw.githubusercontent.com/pyaichatbot/clearship/v0.6.0/examples/merchant-onboarding
    curl -sSfO $B/agent-release.toml -sSfO $B/blocked.json -sSfO $B/passing.json
    ```

3. Run the gate. It prints a JSON report with `"decision": "block"` and exits 1:

    ```sh
    clearship check --policy agent-release.toml --evidence blocked.json --candidate mock-blocked
    ```

4. Run it on the fixed evidence. It prints `"decision": "pass"` and exits 0:

    ```sh
    clearship check --policy agent-release.toml --evidence passing.json --candidate mock-passing
    ```

5. Try your own results. Copy the
    [starter policy](https://github.com/pyaichatbot/clearship/blob/main/examples/policies/starter.toml),
    convert a CSV with `clearship adapt rows`, and add `--report-only` until the decisions look right.

| Exit | Meaning |
| --- | --- |
| 0 | Pass, or a block reported under `--report-only` |
| 1 | Block: the evidence did not meet the policy |
| 2 | Error: inputs missing, invalid or from a different revision |

## What it catches

| Situation | What Clearship does |
| --- | --- |
| A critical case fails while the average looks high | Blocks and names the case ID |
| The pull request lowers the bar in the same change as the agent | With the moving-bar guard on, blocks with `policy_change` unless the looser policy has a recorded approval |
| The build you tested is not the build you ship | Evidence for another revision is an error (exit 2). The `promote` Action stops the deploy unless the artifact digest and model match the approved manifest |

## Works with

| Input | Supported |
| --- | --- |
| Eval results | [promptfoo](https://www.promptfoo.dev/), [Inspect AI](https://inspect.aisi.org.uk/), [DeepEval](https://deepeval.com/), [Langfuse](https://langfuse.com/) experiments, CSV, JSON or JSONL rows (`clearship adapt`) |
| CI | GitHub Actions (one step, installs nothing), GitLab CI (component) |

## Use it in CI

On GitHub Actions, add one step after your evaluator:

```yaml
- uses: pyaichatbot/clearship@ca4db80f394cee528dcd6b89ff4e7e29d3f687d6  # v0.6.0
  with:
    policy: agent-release.toml       # read it from a protected revision
    evidence: evidence.json          # your evaluator's results
```

A block fails the job, writes the decision to the job summary and uploads the
JSON report. The optional
[publisher](https://pyaichatbot.github.io/clearship/integration/#github-actions)
comments on the pull request. See a
[blocked PR](https://github.com/pyaichatbot/clearship-demo/pull/1) and a
[passing PR](https://github.com/pyaichatbot/clearship-demo/pull/2).
For GitLab, follow the [integration guide](https://pyaichatbot.github.io/clearship/integration/#gitlab-ci-component).

## Pick a level

| Level | Start from | Adds |
| --- | --- | --- |
| Starter | [`starter.toml`](https://github.com/pyaichatbot/clearship/blob/main/examples/policies/starter.toml) | Minimum cases, pass rate, critical cases. Run with `--report-only` first. |
| Team | [`team.toml`](https://github.com/pyaichatbot/clearship/blob/main/examples/policies/team.toml) | Severity weights, a cost budget, and the moving-bar guard. |
| Enterprise | [`enterprise.toml`](https://github.com/pyaichatbot/clearship/blob/main/examples/policies/enterprise.toml) | Locked case list, shadow evidence, held-out suite, latency budget, promotion by digest. |

## Status and limits

v0.7.0 is on [PyPI](https://pypi.org/project/clearship/) and the
[GitHub Marketplace](https://github.com/marketplace/actions/clearship-release-gate).
The gate has blocked and passed real changes on
[GitHub](https://github.com/pyaichatbot/clearship-demo/pulls) and on a
self-managed GitLab CE 19.6.3 instance. Enterprise GitLab tiers and
merged-results pipelines are not yet verified. A change that can edit the gate's
own workflow can remove the guard, so run the gate from configuration the change
cannot edit. Read the [roadmap to v1.0](https://pyaichatbot.github.io/clearship/roadmap/).

Based on Anthropic's published FDE process: how its forward-deployed engineers take agents
from acceptance criteria through evaluation and go-live review
([read the article](https://claude.com/resources/articles/how-anthropics-engineers-turn-ideas-into-ai-agents)).
Clearship covers one thread of it: the acceptance criteria stay fixed from the first eval to
sign-off. See [which steps it covers](https://pyaichatbot.github.io/clearship/article-coverage/).
Built with Claude Code.

Licensed under [Apache 2.0](https://github.com/pyaichatbot/clearship/blob/main/LICENSE).

## Contributing

Run the tests with `PYTHONPATH=src python3 -m unittest discover -s tests -v`.
Preview the documentation site with `pip install -r docs/requirements.txt` and
`./scripts/build-docs.sh serve`.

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
