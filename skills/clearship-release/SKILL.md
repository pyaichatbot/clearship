---
name: clearship-release
description: Prepare, verify, and when authorized publish an Clearship package or release, checklist its compatibility and provider guarantees, and record rollback evidence.
---

# Release checklist

- [ ] Confirm the reviewed revision, version, milestone exits, and the publication scope.
- [ ] Review existing CLI, policy, and report compatibility. Provide migration notes for changed behavior.
- [ ] Run targeted and full tests. Build the wheel from the reviewed source, install it in a clean environment, and replay the passing and blocked demos.
- [ ] Check provider claims against real PR/MR and promotion evidence for the advertised paths. Record unresolved paths as unverified in the release notes.
- [ ] Review artifact contents and docs, including dependency and telemetry changes. Exclude credentials and real customer data.
- [ ] Identify the previous known-good artifact and the steps for restoring it. Verify those steps when promotion behavior changes.
- [ ] Prepare release notes and artifact checksums. Publish or tag only when the release owner has authorized it. After publishing, verify the version and artifact through the adoption path and record the outcome.

If any applicable check fails, retain its evidence and fix the issue before
releasing. Re-run affected checks after changing the reviewed revision.
