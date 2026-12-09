---
name: clearship-troubleshoot
description: Diagnose Clearship policy blocks, invalid evidence, CI behavior, promotion issues, and telemetry failures, then feed reproducible findings into maintenance.
---

# Troubleshoot and close the loop

1. Read [the operations guide](../../docs/operations.md). Capture the reported symptom, decision, exit code, tool version, revision, provider run, and input digests. Redact payloads and credentials.
2. Classify the problem as policy, evidence or configuration, CI enforcement, publication or deployment, or telemetry. Inspect the earliest failing boundary.
3. Replay with the same policy, evaluated revision, and sanitized evidence. Change one variable at a time. Verify actual PR or MR state for provider symptoms.
4. Choose the safest effective repair. Retry only a transient, idempotent external step. For a product regression, capture the smallest failing case before fixing it.
5. Record root cause or remaining uncertainty, the mitigation, and verification. Carry a durable product gap into the [maintenance loop](../../docs/delivery-workflow.md).
