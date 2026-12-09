# Observability and troubleshooting

## Current CLI behavior

| Outcome | Exit | What to inspect |
| --- | --- | --- |
| Policy passed | 0 | Candidate, dataset, rule results, and exact input digests in the JSON decision. |
| Policy blocked | 1 | Failed rule IDs and case IDs. Report-only mode leaves the decision blocked and returns 0. |
| Evaluation or I/O error | 2 | Stderr and the JSON error report where writable. Check parsing, expected revision, dataset identity, input availability, and report paths. |

Automation should consume the structured decision and process exit status
together. Logs go to stderr. JSON on stdout or in the report is the public
output. Compare sanitized reports from the same CLI version and input bytes
when reproducing a failure.

## Error handling during implementation

- Return a policy block as a normal decision. Validate caller input at its
  boundary and translate known parse, compatibility, and I/O failures into
  actionable errors. Preserve underlying causes internally with exception
  chaining when translating exceptions.
- Add a small set of stable error identifiers when CI or support needs to
  branch on error type. Initial candidates are `invalid_input`,
  `candidate_mismatch`, `input_unavailable`, and `report_write_failed`.
  The current v0.1 error text and exit code remain the supported surface.
- Catch specific exceptions close to the operation that knows how to handle
  them. When adding a safe top-level unexpected-error handler, emit one
  concise error with a nonzero exit. Keep stack traces available via explicit
  local diagnostics and sanitize sensitive details before sending them onward.
- Keep outputs separated from inputs. Use run-scoped file paths. Where
  readers consume reports concurrently, use temporary-file replacement and
  publish the result only after successful writes. Treat a failed report or
  provider publication as an error in an enforced path.
- Retry only idempotent external operations on transient failures. Cap attempts
  and duration. Before republishing a result, check whether its revision still
  applies. Evidence, approval, configuration, and policy failures need a
  corrected input or an explicit new run.

## OpenTelemetry design

Start with actionable reports and stderr. Add optional OpenTelemetry
instrumentation at the CLI and adapter boundaries once a pilot needs to
correlate runs across systems. The default install stays dependency-free and
makes no telemetry requests. If enabled, the CLI or later service owns SDK
setup, exporter configuration, and shutdown. Keep the policy engine free of
telemetry imports and collector availability outside the decision path.

| Signal | First useful instrumentation |
| --- | --- |
| Traces | One CLI execution span with the resolved exit status. Add a child span for evidence loading or external publication only if its latency or failures need diagnosis. |
| Metrics | Check count and duration, split by bounded decision outcome and mode. Add provider request errors and latency when a provider API call is introduced. |
| Logs | An outcome event and a sanitized diagnostic on failure. Include trace correlation when an active trace exists. Keep machine-readable decisions separate from logs. |

Use OpenTelemetry semantic conventions where stable and document any custom
attributes. The CLI span conventions are in development. If adopting them,
record the nonzero process exit according to those conventions. Preserve
`decision=block` separately from execution errors so an expected policy block
does not inflate operational error alerts. Keep case IDs, commit SHAs, digests,
and run IDs out of metric labels. Keep prompts, raw eval payloads, credentials,
PII, and raw command arguments out of exported telemetry. Test that an exporter
timeout leaves the decision and exit semantics intact, and bound flush time
for short-lived CLI processes. Test with an in-memory exporter where possible.
Report an exporter problem once through local diagnostics.

[OpenTelemetry Python instrumentation](https://opentelemetry.io/docs/languages/python/instrumentation/) · [CLI semantic conventions](https://opentelemetry.io/docs/specs/semconv/cli/cli-spans/)

## Triage in order

| Symptom | First check |
| --- | --- |
| A high pass rate still blocks | Read the entire decision. Compare critical failures and minimum coverage with the agreed policy. |
| CI says candidate mismatch | Compare the evaluator's checkout, declared evidence candidate, and expected job revision. Record whether it is a source, merged-result, queue, or train revision. |
| A blocked job still permits a merge | Verify actual project rules, pipeline type, enforcement mode, job dependencies, and skipped-job behavior. Capture the provider merge state. |
| A job has no report | Confirm input availability, writable output paths, error output, and artifact collection conditions. |
| Telemetry is missing after instrumentation | Reproduce without an exporter first. Check opt-in, endpoint, transport, permissions, and the bounded flush path. Inspect a sanitized local diagnostic. |

Capture the CLI version, command shape, policy and evidence digests, run
reference, decision and exit status. Make a minimal sanitized replay and add
a regression where the product behavior was wrong. Route configuration and
provider failures to the owning maintainer with the relevant evidence.
