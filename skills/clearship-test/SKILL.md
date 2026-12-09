---
name: clearship-test
description: Verify Clearship changes, add focused regression or contract tests, and validate GitHub and GitLab merge or deployment behavior where claimed.
---

# Verify at the right boundary

1. Select the smallest check that proves the changed behavior. Use an offline fixture for domain rules, a CLI test for exit or output contracts, and the actual provider for merge and deployment guarantees.
2. Cover valid policy blocks, malformed inputs, and stale or missing evidence where they affect the change. Test report-only behavior if exit or reporting changes. Use a focused regression for a bug and deterministic fixtures for repeatability.
3. Run the baseline from the repo root:

   ```sh
   PYTHONPATH=src python3 -m unittest discover -s tests -v
   ```

4. Verify serialization and install the built package when packaging or public commands change. Parsing a CI config verifies its syntax. Record the real PR/MR and evaluated revision when checking merge enforcement. Check mismatched artifact rejection when promotion identity changes.
5. For telemetry changes, check redaction, bounded labels, disabled mode, and exporter failure. Use an in-memory exporter or a test double. Record commands, results, and unverified surfaces.
