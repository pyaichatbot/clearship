# Add a preset for your eval tool

`clearship adapt rows` turns any export with one row per result into
Clearship evidence. A *field map* tells it which fields hold the case ID, the
result, and optional labels. A *preset* is a field map that ships with
Clearship, so users of the same tool can run:

```sh
clearship adapt rows --preset <tool> --input results.jsonl \
  --candidate "$EVALUATED_REVISION" --dataset <dataset> --evaluator <tool-and-version> --output evidence.json
```

No tool presets ship yet. Until one does, copy the
[field map template](../examples/mappings/template.toml) and pass it with
`--mapping`. Flags on the command line override the same option in a preset or
mapping.

## What a preset needs

A preset is accepted only with evidence that it reads the tool's real output:

1. **A real export.** Produce it with an exactly pinned tool version
   (`pip install my-eval-tool==1.2.3`), in a scratch environment, offline, with
   no API keys. Use deterministic or mock metrics. Replace inputs, outputs and
   any personal or customer data with made-up values, and keep the field names.
2. **A row-shaped file.** The export must be a `.json` array, `.jsonl` or
   `.csv` file, with one row per result. A file that nests results inside an
   object does not fit `adapt rows`; open an issue instead, because it needs a
   dedicated adapter.
3. **A stable case ID in every row.** Clearship never uses row positions as
   IDs, because a locked case list and the baseline diff depend on stable IDs.
4. **The field map**, `src/clearship/presets/<tool>.toml`, in the
   [template](../examples/mappings/template.toml) format, with `tool` set to the
   tool name and the exact version you exported from. The name must be
   lowercase letters, digits and hyphens.
5. **The sample**, `tests/fixtures/presets/<tool>.<csv|json|jsonl>`. The test
   suite converts every shipped preset's sample and fails when one is missing
   or does not convert.

Run the tests before you open the pull request:

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

To propose a preset without code, open an issue with the "Preset for an eval
tool" template and attach the sample export.

## Checked tools

| Tool | Status |
| --- | --- |
| promptfoo | Dedicated adapter, `clearship adapt promptfoo`, checked against real runs. |
| Inspect AI | Dedicated adapter, `clearship adapt inspect`, checked against real runs. |
| DeepEval 4.3.7 | Dedicated adapter, `clearship adapt deepeval`, checked against a real offline run. Its saved test run nests results in a `testCases` array, so it needs the adapter rather than a preset. |
| Langfuse | Dedicated adapter, `clearship adapt langfuse`, for experiment items with their scores. One trace carries several scores, so it needs the adapter rather than a preset. |

Clearship documents only tools it has checked this way.
