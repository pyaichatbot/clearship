# Delivery and maintenance loops

This workflow adapts Anthropic's artifact-driven Plan, Design, Build, Test,
Deploy, and Maintain stages to a small OSS repository. One issue or PR body
can hold the intent, design, and plan. Preserve the evidence at the PR/MR
and release boundaries. Use [the change brief](templates/change.md) when a
change needs more than a short description.

| Loop | Starts with | Exit evidence | If evidence fails |
| --- | --- | --- | --- |
| **Implementation** | An issue or request with outcome, scope, and acceptance checks. | Small diff, fixtures or tests where needed, verified commands, and docs for changed behavior. | Reproduce and correct the smallest failing behavior. Revisit the design if a contract assumption changes. |
| **Delivery** | A reviewed revision and its passing test evidence. | Package built from that revision, installed demo replay, documented provider capabilities, release approval, and published artifact verification when authorized. | Stop promotion, retain evidence, resolve the violated check, and verify the new revision or artifact. |
| **Maintenance** | Support report, CI failure, or operational alert. | Sanitized reproduction, affected versions and stages, fix or mitigation, and regression coverage when useful. Feed the finding into a new change brief. | Escalate with current evidence and an owner when remediation or a production decision needs judgment. |

For routine changes, the brief and verification notes belong in the same
issue or PR/MR. For a new public contract, trust boundary, or persistent
component, record trade-offs and compatibility impact in the brief and
update the canonical design. Record only durable decisions in the repository.

## Use AI at the boundaries

1. Give the agent the user outcome, affected contracts, fixtures, permissions,
   and a measurable stop condition. Ask it to inspect the path before editing.
2. Allow the agent to draft the change, reproduce failures, write tests, and
   summarize evidence. Have it cite the actual command output and surface
   assumptions. Use the same skills for human and AI contributions.
3. Use deterministic checks for supported behavior. Treat AI review as another
   source of findings and verify those findings. Maintain independent review
   for changes to policy semantics, provider enforcement, and deployment trust.
4. Use human ownership for contract breaks, exceptions, merge authorization,
   and publishing. Begin with manually invoked loops. Automate repeatable,
   observable checks when there is evidence of repetition, reliable inputs,
   a bounded retry path, and an identified owner.

A reported bug should flow from sanitized reproduction to a targeted
regression, change, and verified release. A provider outage may require
operator mitigation and escalation with no code change. Measure time to first
verified CI pass, reproducibility of incidents, and issues escaping releases
before adding workflow automation.

[Anthropic's AI-native SDLC playbook](https://claude.com/resources/articles/the-ai-native-sdlc-playbook)
