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
