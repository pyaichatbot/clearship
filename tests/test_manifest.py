import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from clearship.cli import main

V2 = Path(__file__).resolve().parent / "fixtures" / "v2"


class ManifestTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        previous = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous)
        Path("prompts").mkdir()
        Path("prompts/system.md").write_text("system prompt\n")
        Path("tools.json").write_text('{"tools": []}\n')
        Path("skills/review").mkdir(parents=True)
        Path("skills/review/SKILL.md").write_text("skill\n")
        Path("app.whl").write_bytes(b"artifact")
        shutil.copy(V2 / "policy.toml", "policy.toml")
        shutil.copy(V2 / "passing.json", "passing.json")
        self.assertEqual(self.cli("check", "--policy", "policy.toml", "--evidence", "passing.json",
                                  "--candidate", "fixture-revision", "--report", "report.json")[0], 0)

    def cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            status = main(list(argv))
        return status, out.getvalue()

    def create(self, *extra, report="report.json"):
        return self.cli(
            "manifest", "create", "--artifact", "app.whl", "--behavior", "prompt=prompts/system.md",
            "--behavior", "tools=tools.json", "--behavior", "skills=skills", "--model-id", "model-2026-01",
            "--policy", "policy.toml", "--evidence", "passing.json", "--report", report,
            "--decision-owner", "release-owner", "--tech-lead", "tech-lead", "--sme-lead", "sme-lead",
            "--rollback-trigger", "critical errors above 1% for 15 minutes", "--rollout-mode", "canary",
            "--output", "manifest.json", *extra,
        )

    def verify(self, *extra):
        if "--model-id" not in extra:
            extra += ("--model-id", "model-2026-01")
        status, out = self.cli("manifest", "verify", "--manifest", "manifest.json", *extra)
        return status, json.loads(out) if out else None

    def test_untouched_release_verifies_and_model_id_is_required(self):
        self.assertEqual(self.create()[0], 0)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(["manifest", "verify", "--manifest", "manifest.json"])
        status, result = self.verify("--model-id", "model-2026-01")
        self.assertEqual((status, result["failures"]), (0, []))

    def test_changed_artifact_prompt_tools_or_model_fail_verification(self):
        self.assertEqual(self.create()[0], 0)
        Path("app.whl").write_bytes(b"replacement")
        Path("prompts/system.md").write_text("edited prompt\n")
        Path("tools.json").write_text('{"tools": ["shell"]}\n')
        Path("skills/review/extra.md").write_text("new file\n")
        status, result = self.verify("--model-id", "model-2026-02")
        self.assertEqual(status, 1)
        self.assertEqual(result["failures"], ["artifact", "behavior:prompt", "behavior:skills", "behavior:tools", "model_id"])

    def test_missing_decision_owner_or_rollback_trigger_fails_verification(self):
        self.assertEqual(self.create()[0], 0)
        data = json.loads(Path("manifest.json").read_text())
        del data["decision_owner"]
        data["rollback_trigger"] = " "
        Path("manifest.json").write_text(json.dumps(data))
        status, result = self.verify()
        self.assertEqual(status, 1)
        self.assertEqual(result["failures"], ["decision_owner", "rollback_trigger"])

    def test_external_artifact_digest_must_match_the_deployed_one(self):
        digest = "sha256:" + "a" * 64
        self.assertEqual(self.cli(
            "manifest", "create", "--artifact-digest", digest, "--behavior", "prompt=prompts/system.md",
            "--model-id", "m", "--policy", "policy.toml", "--evidence", "passing.json", "--report", "report.json",
            "--decision-owner", "o", "--tech-lead", "t", "--sme-lead", "s", "--rollback-trigger", "r",
            "--rollout-mode", "full", "--output", "manifest.json")[0], 0)
        self.assertEqual(self.verify("--artifact-digest", digest, "--model-id", "m")[0], 0)
        # a digest-only manifest cannot verify without the digest being deployed
        self.assertEqual(self.verify("--model-id", "m")[0], 2)
        self.assertEqual(self.verify("--artifact-digest", "sha256:" + "b" * 64, "--model-id", "m")[1]["failures"], ["artifact"])

    def test_blocked_report_or_mismatched_policy_cannot_be_released(self):
        report = json.loads(Path("report.json").read_text())
        report["decision"] = "block"
        Path("blocked.json").write_text(json.dumps(report))
        self.assertEqual(self.create(report="blocked.json")[0], 2)
        Path("policy.toml").write_text(Path("policy.toml").read_text() + "\n")
        self.assertEqual(self.create()[0], 2)

    def test_malformed_manifest_is_an_input_error(self):
        Path("manifest.json").write_text('{"schema_version": 2}')
        self.assertEqual(self.verify()[0], 2)
        Path("manifest.json").write_text("not json")
        self.assertEqual(self.verify()[0], 2)

    def test_deleted_symlinked_or_unparsable_files_fail_verification(self):
        self.assertEqual(self.create()[0], 0)
        Path("tools.json").unlink()
        Path("prompts/system.md").unlink()
        os.symlink("app.whl", "prompts/system.md")
        Path("report.json").write_text("not json")
        status, out = self.verify()
        self.assertEqual(status, 1)
        self.assertEqual(out["failures"], ["behavior:prompt", "behavior:tools", "report", "report_decision"])


if __name__ == "__main__":
    unittest.main()
