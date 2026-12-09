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

    def test_mapping_template_is_a_valid_mapping(self):
        import tomllib
        template = tomllib.loads((Path(__file__).parent.parent / "examples/mappings/template.toml").read_text())
        self.assertLessEqual(template.keys(), {"tool", "id_field", "pass_field", "score_field", "min_score", "severity_field", "slices_field"})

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


class RecipeTests(unittest.TestCase):
    def test_every_recipe_converts_its_sample_export(self):
        """examples/mappings/<tool>.toml needs tests/fixtures/mappings/<tool>.<csv|json|jsonl>."""
        import contextlib
        import io
        root = Path(__file__).parent.parent
        for recipe in sorted((root / "examples/mappings").glob("*.toml")):
            if recipe.stem == "template":
                continue
            samples = [path for path in (root / "tests/fixtures/mappings").glob(recipe.stem + ".*")]
            self.assertEqual(len(samples), 1, f"{recipe.name} needs exactly one sample export")
            with tempfile.TemporaryDirectory() as work, contextlib.redirect_stderr(io.StringIO()):
                output = Path(work) / "evidence.json"
                status = main(["adapt", "rows", "--input", str(samples[0]), "--mapping", str(recipe), "--candidate", "r",
                               "--dataset", "d", "--evaluator", recipe.stem, "--output", str(output)])
                self.assertEqual(status, 0, recipe.name)
                self.assertTrue(json.loads(output.read_text())["cases"], recipe.name)
