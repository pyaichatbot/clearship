---
name: clearship-review
description: Review Clearship diffs for policy correctness, compatibility, trust boundaries, enterprise and OSS installability, and operational failure handling.
---

# Review changes against the stated outcome

1. Read the intent, then inspect the diff and entry points independently. Verify public behavior against tests, fixtures, and documented migration expectations.
2. For gate changes, check who controls the evaluated revision, policy, producer, and publication. Verify that missing or superseded results cannot yield a passing decision through the supported path.
3. Review trouble paths alongside success paths. Look for unsafe retries, corrupted or stale output, secrets in reports or telemetry, and coupling between policy and platform I/O.
4. Challenge each new dependency or abstraction. Identify concrete correctness, operability, or maintenance benefits before retaining it.
5. Rank actionable findings with file references and observable consequences. Distinguish live verification gaps from reproduced defects and document material residual uncertainty.
