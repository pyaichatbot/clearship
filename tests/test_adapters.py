import json
import tempfile
import unittest
from pathlib import Path

from clearship import adapters
from clearship.cli import main
from clearship.policy import InputError

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "adapters"


def load(name):
    return json.loads((FIXTURES / name).read_text())


class AdapterTests(unittest.TestCase):
    def test_version_matches_package_metadata(self):
        import tomllib
        import clearship
        project = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())["project"]
        self.assertEqual(clearship.__version__, project["version"])

    def test_both_tools_map_repeats_to_trials_and_keep_explicit_labels(self):
        promptfoo = adapters.promptfoo(load("promptfoo.json"), "e612345", "ds-v2", "promptfoo-v1")
        inspect = adapters.inspect(load("inspect.json"), "e612345", "ds-v2", "inspect-v1")
        self.assertEqual(promptfoo["cases"], inspect["cases"])
        self.assertEqual(
            promptfoo["cases"][0],
            {"id": "missing-identity-document", "trials": [True, True], "severity": "critical", "slices": ["high-risk-merchant"]},
        )
        self.assertEqual(promptfoo["cases"][1]["trials"], [True, False])

    def test_promptfoo_without_stable_id_is_an_actionable_error(self):
        data = load("promptfoo.json")
        del data["results"]["results"][2]["testCase"]["metadata"]["id"]
        with self.assertRaisesRegex(InputError, "test 1 has no metadata.id"):
            adapters.promptfoo(data, "e612345", "ds-v2", "promptfoo-v1")

    def test_promptfoo_mixed_providers_and_label_drift_are_errors(self):
        data = load("promptfoo.json")
        data["results"]["results"][3]["provider"]["id"] = "other"
        with self.assertRaisesRegex(InputError, "mixes providers"):
            adapters.promptfoo(data, "e612345", "ds-v2", "promptfoo-v1")
        data = load("promptfoo.json")
        data["results"]["results"][3]["promptIdx"] = 1
        with self.assertRaisesRegex(InputError, "mixes providers or prompts"):
            adapters.promptfoo(data, "e612345", "ds-v2", "promptfoo-v1")
        data = load("promptfoo.json")
        data["results"]["results"][3]["testCase"]["metadata"]["severity"] = "critical"
        with self.assertRaisesRegex(InputError, "different severity"):
            adapters.promptfoo(data, "e612345", "ds-v2", "promptfoo-v1")

    def test_inspect_rejects_unfinished_logs_and_non_binary_scores(self):
        data = load("inspect.json")
        data["status"] = "error"
        with self.assertRaisesRegex(InputError, "only a successful eval"):
            adapters.inspect(data, "e612345", "ds-v2", "inspect-v1")
        for value in (0.5, "P", 2):
            data = load("inspect.json")
            data["samples"][0]["scores"]["match"]["value"] = value
            with self.assertRaisesRegex(InputError, "not pass/fail"):
                adapters.inspect(data, "e612345", "ds-v2", "inspect-v1")

    def test_inspect_binary_eval_log_gets_a_conversion_hint(self):
        import contextlib, io
        with tempfile.TemporaryDirectory() as work:
            log = Path(work) / "run.eval"
            log.write_bytes(b"PK\x03\x04\x89binary")
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                status = main(["adapt", "inspect", "--input", str(log), "--candidate", "r", "--dataset", "d", "--evaluator", "e"])
        self.assertEqual(status, 2)
        self.assertIn("inspect log convert --to json --output-dir", stderr.getvalue())

    def test_inspect_needs_scorer_choice_when_several_exist(self):
        data = load("inspect.json")
        for sample in data["samples"]:
            sample["scores"]["other"] = {"value": "I"}
        with self.assertRaisesRegex(InputError, "--scorer"):
            adapters.inspect(data, "e612345", "ds-v2", "inspect-v1")
        evidence = adapters.inspect(data, "e612345", "ds-v2", "inspect-v1", scorer="match")
        self.assertEqual(evidence["cases"][1]["trials"], [True, False])

    def test_cli_output_feeds_check(self):
        with tempfile.TemporaryDirectory() as work:
            evidence = Path(work) / "evidence.json"
            status = main(
                ["adapt", "inspect", "--input", str(FIXTURES / "inspect.json"), "--candidate", "e612345",
                 "--dataset", "merchant-onboarding-v2", "--evaluator", "inspect-v1", "--output", str(evidence)]
            )
            self.assertEqual(status, 0)
            self.assertEqual(json.loads(evidence.read_text())["schema_version"], 2)
            bad = Path(work) / "bad.json"
            bad.write_text("{}")
            self.assertEqual(
                main(["adapt", "promptfoo", "--input", str(bad), "--candidate", "e612345",
                      "--dataset", "d", "--evaluator", "e"]),
                2,
            )


if __name__ == "__main__":
    unittest.main()


class DeepEvalTests(unittest.TestCase):
    """deepeval.json is a real DeepEval 4.3.7 saved test run (offline, deterministic metric, no API keys)."""

    def setUp(self):
        self.data = load("deepeval.json")

    def test_named_cases_become_trials_with_labels(self):
        self.data["testCases"] = [row for row in self.data["testCases"] if row["name"] != "test_case_4"]
        evidence = adapters.deepeval(self.data, "e612345", "ds-v2", "deepeval-4.3.7")
        self.assertEqual(evidence["cases"], [
            {"id": "greeting", "trials": [True]},
            {"id": "leak-check", "trials": [False], "severity": "normal"},
            {"id": "refund-ok", "trials": [True, False], "severity": "critical", "slices": ["eu"]},
        ])

    def test_unnamed_errored_or_conversational_cases_are_rejected(self):
        with self.assertRaisesRegex(InputError, "no stable name"):
            adapters.deepeval(self.data, "e612345", "ds-v2", "deepeval-4.3.7")  # DeepEval named it test_case_4
        self.data["testCases"] = self.data["testCases"][:1]
        self.data["testCases"][0]["success"] = None
        with self.assertRaisesRegex(InputError, "no boolean success"):
            adapters.deepeval(self.data, "e612345", "ds-v2", "deepeval-4.3.7")
        with self.assertRaisesRegex(InputError, "conversational"):
            adapters.deepeval({"testCases": [], "conversationalTestCases": [{}]}, "e612345", "ds-v2", "d")
        with self.assertRaisesRegex(InputError, "testCases"):
            adapters.deepeval([], "e612345", "ds-v2", "d")

    def test_cli_converts_the_export(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as work:
            source = Path(work) / "run.json"
            self.data["testCases"] = self.data["testCases"][:3]
            source.write_text(json.dumps(self.data))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                status = main(["adapt", "deepeval", "--input", str(source), "--candidate", "e612345",
                               "--dataset", "ds-v2", "--evaluator", "deepeval-4.3.7"])
            self.assertEqual(status, 0)
            self.assertEqual([case["id"] for case in json.loads(out.getvalue())["cases"]], ["leak-check", "refund-ok"])

class RowsAndDoctorTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.directory = Path(work.name)

    def adapt(self, name, text, *options):
        source = self.directory / name
        source.write_text(text)
        output = self.directory / "evidence.json"
        import contextlib
        import io
        with contextlib.redirect_stderr(io.StringIO()):
            status = main(["adapt", "rows", "--input", str(source), "--candidate", "e612345", "--dataset", "ds-v2",
                           "--evaluator", "tool-v1", "--output", str(output), *options])
        return status, json.loads(output.read_text())["cases"] if status == 0 else None

    def test_jsonl_score_threshold_and_nested_fields(self):
        lines = [
            {"input": {"id": "a"}, "scores": {"faithfulness": 0.9}, "tier": "critical"},
            {"input": {"id": "a"}, "scores": {"faithfulness": 0.79}, "tier": "critical"},
            {"input": {"id": "b"}, "scores": {"faithfulness": 0.8}, "tier": "normal"},
        ]
        status, cases = self.adapt("r.jsonl", "\n".join(json.dumps(line) for line in lines), "--id-field", "input.id",
                                   "--score-field", "scores.faithfulness", "--min-score", "0.8", "--severity-field", "tier")
        self.assertEqual(status, 0)
        self.assertEqual(cases, [{"id": "a", "trials": [True, False], "severity": "critical"},
                                 {"id": "b", "trials": [True], "severity": "normal"}])

    def test_csv_pass_field_and_slices(self):
        status, cases = self.adapt("r.csv", "test_id,success,slices\nx,true,eu;high-risk\nx,1,eu;high-risk\ny,false,\n",
                                   "--id-field", "test_id", "--pass-field", "success", "--slices-field", "slices")
        self.assertEqual(status, 0)
        self.assertEqual(cases, [{"id": "x", "trials": [True, True], "slices": ["eu", "high-risk"]},
                                 {"id": "y", "trials": [False]}])

    def test_missing_id_bad_values_and_option_misuse_exit_2(self):
        self.assertEqual(self.adapt("r.json", '[{"ok": true}]', "--id-field", "id", "--pass-field", "ok")[0], 2)
        self.assertEqual(self.adapt("r.json", '[{"id": "a", "ok": "yes"}]', "--id-field", "id", "--pass-field", "ok")[0], 2)
        self.assertEqual(self.adapt("r.json", '[{"id": "a", "s": true}]', "--id-field", "id", "--score-field", "s", "--min-score", "1")[0], 2)
        self.assertEqual(self.adapt("r.json", '[{"id": "a", "s": 1}]', "--id-field", "id", "--score-field", "s")[0], 2)
        self.assertEqual(self.adapt("r.json", '[{"id": "a", "ok": true}]', "--id-field", "id", "--pass-field", "ok", "--score-field", "s")[0], 2)

    def test_doctor_reports_compatibility_and_fails_on_mismatch(self):
        import contextlib
        import io
        v2 = Path(__file__).resolve().parent / "fixtures" / "v2"
        example = Path(__file__).resolve().parents[1] / "examples" / "merchant-onboarding"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["doctor", "--policy", str(v2 / "policy.toml"), "--evidence", str(v2 / "passing.json"),
                                   "--candidate", "fixture-revision"]), 0)
        self.assertIn("the check would return pass", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["doctor", "--policy", str(example / "agent-release.toml"), "--evidence", str(v2 / "passing.json"),
                                   "--candidate", "fixture-revision"]), 2)
        self.assertIn("FAIL policy and evidence: evidence dataset does not match", out.getvalue())

    def test_mapping_file_fills_row_options_and_flags_override_it(self):
        csv_text = "case,score,ok\na,0.9,false\nb,0.4,true\n"
        mapping = self.directory / "mapping.toml"
        mapping.write_text('tool = "x 1"\nid_field = "case"\nscore_field = "score"\nmin_score = 0.5\n')
        status, cases = self.adapt("rows.csv", csv_text, "--mapping", str(mapping))
        self.assertEqual(status, 0)
        self.assertEqual([(case["id"], case["trials"]) for case in cases], [("a", [True]), ("b", [False])])
        status, cases = self.adapt("rows.csv", csv_text, "--mapping", str(mapping), "--min-score", "0.95")
        self.assertEqual([case["trials"] for case in cases], [[False], [False]])
        mapping.write_text('id_feild = "case"\n')
        self.assertEqual(self.adapt("rows.csv", csv_text, "--mapping", str(mapping))[0], 2)

    def test_preset_loads_by_name_and_flags_override_it(self):
        from unittest import mock
        from clearship import cli
        presets = self.directory / "presets"
        presets.mkdir()
        (presets / "some-tool.toml").write_text('tool = "some-tool 1.0.0"\nid_field = "case"\npass_field = "ok"\n')
        csv_text = "case,ok,other\na,true,false\n"
        with mock.patch.object(cli, "_PRESETS", presets):
            status, cases = self.adapt("rows.csv", csv_text, "--preset", "some-tool")
            self.assertEqual((status, cases), (0, [{"id": "a", "trials": [True]}]))
            status, cases = self.adapt("rows.csv", csv_text, "--preset", "some-tool", "--pass-field", "other")
            self.assertEqual(cases, [{"id": "a", "trials": [False]}])
            for name in ("missing", "../some-tool", "Some-Tool"):
                self.assertEqual(self.adapt("rows.csv", csv_text, "--preset", name)[0], 2, name)
            mapping = self.directory / "m.toml"
            mapping.write_text('id_field = "case"\n')
            self.assertEqual(self.adapt("rows.csv", csv_text, "--preset", "some-tool", "--mapping", str(mapping))[0], 2)

    def test_mapping_template_is_a_valid_field_map(self):
        import tomllib
        template = tomllib.loads((Path(__file__).resolve().parents[1] / "examples/mappings/template.toml").read_text())
        self.assertLessEqual(template.keys(), {"tool", "id_field", "pass_field", "score_field", "min_score", "severity_field", "slices_field"})


class PresetTests(unittest.TestCase):
    def test_every_shipped_preset_converts_its_sample_export(self):
        """src/clearship/presets/<tool>.toml needs tests/fixtures/presets/<tool>.<csv|json|jsonl> from a real export."""
        import contextlib
        import io
        import tomllib
        from clearship import cli
        if not cli._PRESETS.is_dir():
            return
        samples = Path(__file__).resolve().parent / "fixtures" / "presets"
        for preset in sorted(item for item in cli._PRESETS.iterdir() if item.name.endswith(".toml")):
            name = preset.name[:-5]
            self.assertIsInstance(tomllib.loads(preset.read_text()).get("tool"), str, f"{name} must name the tool and version")
            found = [path for path in samples.glob(name + ".*") if path.suffix in (".csv", ".json", ".jsonl")]
            self.assertEqual(len(found), 1, f"preset {name} needs exactly one sample export")
            with tempfile.TemporaryDirectory() as work, contextlib.redirect_stderr(io.StringIO()):
                output = Path(work) / "evidence.json"
                status = main(["adapt", "rows", "--input", str(found[0]), "--preset", name, "--candidate", "r",
                               "--dataset", "d", "--evaluator", name, "--output", str(output)])
            self.assertEqual(status, 0, name)


class LangfuseTests(unittest.TestCase):
    """langfuse.json is a real export: GET /api/public/experiment-items (fields=core,dataset,io,itemMetadata,scores),
    two pages, from Langfuse 4.95.0 self-hosted and SDK 5.3.0 via scripts/langfuse-sample-export.py."""

    RULES = ["task_solved>=0.8", "right_tools", "outcome=@expectedOutput.outcome"]

    def setUp(self):
        self.data = load("langfuse.json")

    def convert(self, rules=None, data=None, **labels):
        parsed = [adapters.langfuse_requirement(rule) for rule in (rules or self.RULES)]
        return adapters.langfuse(self.data if data is None else data, "e612345", "onboarding-v2", "langfuse", parsed, **labels)

    def test_every_required_score_must_pass_and_labels_come_from_item_metadata(self):
        evidence = self.convert(severity_field="experimentItemMetadata.severity")
        self.assertEqual({case["id"]: (case["trials"], case["severity"]) for case in evidence["cases"]}, {
            "address-change": ([True], "minor"),
            "missing-identity-document": ([False], "critical"),
            "sanctions-hit": ([True], "critical"),
            "standard-onboarding": ([True], "major"),
        })

    def test_each_rule_kind_decides_on_its_own_score(self):
        def passing(rules):
            return [case["id"] for case in self.convert(rules)["cases"] if all(case["trials"])]
        everyone = ["address-change", "missing-identity-document", "sanctions-hit", "standard-onboarding"]
        self.assertEqual(passing(["task_solved>=0.8"]), [c for c in everyone if c != "missing-identity-document"])
        self.assertEqual(passing(["task_solved<=0.5"]), ["missing-identity-document"])
        self.assertEqual(passing(["right_tools"]), [c for c in everyone if c != "missing-identity-document"])
        self.assertEqual(passing(["outcome=answered|refused"]), everyone)
        self.assertEqual(passing(["outcome=refused"]), ["sanctions-hit"])

    def test_repeated_dataset_items_are_trials(self):
        repeat = json.loads(json.dumps(self.data[1]["data"][0]))
        repeat["id"] = "another-run-item"
        next(score for score in repeat["scores"] if score["name"] == "right_tools")["value"] = False
        self.data[1]["data"].append(repeat)
        trials = {case["id"]: case["trials"] for case in self.convert()["cases"]}
        self.assertEqual(trials[repeat["experimentItemId"]], [True, False])

    def test_expected_label_also_reads_decoded_objects(self):
        for page in self.data:
            for item in page["data"]:
                item["expectedOutput"] = json.loads(item["expectedOutput"])
        self.assertEqual([case["trials"] for case in self.convert()["cases"]], [[True], [False], [True], [True]])

    def test_incomplete_or_ambiguous_exports_are_input_errors(self):
        cases = [
            (lambda d: d[0]["data"][0].update(scores=[s for s in d[0]["data"][0]["scores"] if s["name"] != "outcome"]),
             "no 'outcome' score"),
            (lambda d: d[0]["data"][0].pop("scores"), "fields=core,dataset,scores"),
            (lambda d: d[0]["data"][0].pop("experimentItemId"), "no experimentItemId"),
            (lambda d: d[0]["data"][0]["scores"].append(dict(d[0]["data"][0]["scores"][0])), "twice"),
            (lambda d: d[0]["data"][0].update(experimentId="other"), "mixes experiments"),
            (lambda d: d.append(d[1]), "appears twice"),
            (lambda d: d[0]["data"][0].update(expectedOutput='{"result": "escalated"}'), "no expected label"),
            (lambda d: d[0]["data"][0].update(expectedOutput="not json"), "no expected label"),
            (lambda d: d.pop(), "next cursor"),
        ]
        for change, message in cases:
            with self.subTest(message=message):
                data = json.loads(json.dumps(self.data))
                change(data)
                with self.assertRaisesRegex(InputError, message):
                    self.convert(data=data)
        with self.assertRaisesRegex(InputError, "not a page"):
            self.convert(data=[{"items": []}])

    def test_rules_must_match_the_score_type(self):
        for rule, message in [("task_solved", "not BOOLEAN"), ("right_tools>=1", "not NUMERIC"),
                              ("task_solved=high", "not CATEGORICAL")]:
            with self.subTest(rule=rule), self.assertRaisesRegex(InputError, message):
                self.convert([rule])
        for rule in ["", "a>=x", "a=", "a=@", "a=x|"]:
            with self.subTest(rule=rule), self.assertRaises(InputError):
                adapters.langfuse_requirement(rule)
        with self.assertRaisesRegex(InputError, "at least one"):
            adapters.langfuse(self.data, "e612345", "d", "e", [])
        with self.assertRaisesRegex(InputError, "only once"):
            self.convert(["right_tools", "right_tools"])

    def test_cli_output_blocks_the_critical_case_in_check(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as work:
            work = Path(work)
            evidence = work / "evidence.json"
            args = ["adapt", "langfuse", "--input", str(FIXTURES / "langfuse.json"), "--candidate", "e612345",
                    "--dataset", "onboarding-v2", "--evaluator", "langfuse", "--output", str(evidence),
                    "--severity-field", "experimentItemMetadata.severity"]
            for rule in self.RULES:
                args += ["--require", rule]
            self.assertEqual(main(args), 0)
            policy = work / "policy.toml"
            policy.write_text('schema_version = 1\ndataset = "onboarding-v2"\nmin_cases = 4\n'
                              'min_pass_percent = 75\ncritical_cases = ["missing-identity-document"]\n')
            with contextlib.redirect_stdout(io.StringIO()) as out:
                status = main(["check", "--policy", str(policy), "--evidence", str(evidence), "--candidate", "e612345"])
            self.assertEqual(status, 1)
            self.assertEqual(json.loads(out.getvalue())["failed_case_ids"], ["missing-identity-document"])
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(args[:-2] + ["--id-field", "x"]), 2)
                self.assertEqual(main(["adapt", "deepeval", "--input", str(evidence), "--candidate", "e",
                                       "--dataset", "d", "--evaluator", "e", "--require", "x"]), 2)
