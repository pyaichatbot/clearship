---
name: clearship-design
description: Design Clearship features, public contracts, provider integrations, and deployment verification before implementation. Use when changing a layer boundary, input or output contract, or enforcement guarantee.
---

# Design an Clearship change

1. Read [the architecture](../../docs/architecture.md), [roadmap](../../docs/roadmap.md), and the affected contract. Locate the existing caller and its verification path.
2. Use the [change brief](../../docs/templates/change.md) to define the user outcome, milestone, affected layer, and one observable acceptance check. An issue or PR body is enough.
3. Compare a direct change with any new abstraction. Add a seam when a second caller or implementation, compatibility constraint, or hard external effect justifies it.
4. For CI and deployment, identify the evaluated revision, trusted policy and evidence source, publishing authority, and the behavior on missing inputs or stale decisions.
5. State compatibility, error and observability implications. Update the canonical architecture for durable decisions. Leave deferred components out of the implementation plan until a real requirement earns them.
