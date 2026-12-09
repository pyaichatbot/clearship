---
name: clearship-implement
description: Implement or refactor a scoped Clearship change through its normal entry point, keeping the diff small, contracts stable, and policy decisions deterministic.
---

# Implement the smallest complete change

1. Read the [architecture](../../docs/architecture.md) and the accepted outcome. Trace the normal caller from CLI or CI through the policy decision and report.
2. State assumptions and one check that demonstrates success. Reproduce a bug before editing where possible. Work in a short loop of reproduce, change, and verify.
3. Change the smallest complete path. Reuse existing models and validation. Type public boundaries, keep I/O at the edges, and keep abstractions concrete until multiple real uses justify them.
4. Preserve existing input and output behavior. Keep expected policy blocks separate from input or execution errors. Follow the [error-handling rules](../../docs/operations.md) for new boundaries.
5. Review the diff for unrelated formatting, unused code, and speculative dependencies. Run [the relevant verification](../clearship-test/SKILL.md) and record results and unresolved provider checks.
