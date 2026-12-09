"""Build and verify an immutable release manifest.

The manifest binds the deployable artifact, its behavior configuration
(prompt, tools, skills and model ID), the policy, evidence and passing report,
and the people and plan that own the release. Verification recomputes every
digest from the files on disk, so a swapped file shows up as a named failure.
"""

import hashlib
import json
import re
from pathlib import Path

from clearship.policy import InputError

SCHEMA_VERSION = 1
ROLLOUT_MODES = ("shadow", "canary", "staged", "full")
_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:/@+-]{0,255}", re.ASCII)
_SHA256 = re.compile(r"[0-9a-f]{64}", re.ASCII)
_FIELDS = {
    "schema_version", "candidate", "artifact", "behavior", "policy", "evidence", "report",
    "decision_owner", "operating_owners", "rollback_trigger", "rollout_mode",
}


def digest_path(path: Path) -> str:
    """SHA-256 of a file, or of a directory's sorted `<sha256>  <relative path>` lines."""
    if path.is_symlink():
        raise InputError(f"{path} is a symbolic link; point at the real file")
    if path.is_file():
        return hashlib.sha256(path.read_bytes()).hexdigest()
    if not path.is_dir():
        raise InputError(f"{path} does not exist")
    lines = []
    for item in sorted(path.rglob("*")):
        if item.is_symlink():
            raise InputError(f"{item} is a symbolic link; point at the real file")
        if item.is_file():
            lines.append(f"{hashlib.sha256(item.read_bytes()).hexdigest()}  {item.relative_to(path).as_posix()}\n")
    if not lines:
        raise InputError(f"{path} is an empty directory")
    return hashlib.sha256("".join(lines).encode()).hexdigest()


def _identifier(value, field):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise InputError(f"{field} must be a valid identifier")
    return value


def _trigger(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 500 or "\n" in value:
        raise InputError("rollback trigger must be one non-empty line of at most 500 characters")
    return value


def build(*, artifact, behavior, model_id, policy, evidence, report, report_data,
          decision_owner, tech_lead, sme_lead, rollback_trigger, rollout_mode):
    """Create a manifest; `artifact` is a path or `sha256:<hex>`, `behavior` maps names to paths."""
    if not isinstance(report_data, dict) or report_data.get("decision") != "pass":
        raise InputError("a release manifest needs a passing decision report")
    entries = {"policy": policy, "evidence": evidence}
    files = {name: {"path": path.as_posix(), "sha256": digest_path(path)} for name, path in entries.items()}
    for name in ("policy", "evidence"):
        if report_data.get(f"{name}_sha256") != files[name]["sha256"]:
            raise InputError(f"report {name}_sha256 does not match {entries[name]}")
    if rollout_mode not in ROLLOUT_MODES:
        raise InputError(f"rollout mode must be one of {', '.join(ROLLOUT_MODES)}")
    if not behavior:
        raise InputError("name at least one behavior file, for example --behavior prompt=prompts/system.md")
    return {
        "schema_version": SCHEMA_VERSION,
        "candidate": _identifier(report_data.get("candidate"), "report candidate"),
        "artifact": _artifact(artifact),
        "behavior": {
            "model_id": _identifier(model_id, "model ID"),
            "files": {
                _identifier(name, "behavior name"): {"path": path.as_posix(), "sha256": digest_path(path)}
                for name, path in sorted(behavior.items())
            },
        },
        "policy": files["policy"],
        "evidence": files["evidence"],
        "report": {"path": report.as_posix(), "sha256": digest_path(report)},
        "decision_owner": _identifier(decision_owner, "decision owner"),
        "operating_owners": {
            "tech_lead": _identifier(tech_lead, "tech lead"),
            "sme_lead": _identifier(sme_lead, "SME lead"),
        },
        "rollback_trigger": _trigger(rollback_trigger),
        "rollout_mode": rollout_mode,
    }


def _artifact(value):
    if isinstance(value, str) and value.startswith("sha256:"):
        if not _SHA256.fullmatch(value[7:]):
            raise InputError("artifact digest must be sha256:<64 lowercase hex>")
        return {"sha256": value[7:]}
    return {"path": value.as_posix(), "sha256": digest_path(value)}


def _file_entry(value, field, with_path=True):
    keys = {"path", "sha256"} if with_path else {"sha256"}
    if (
        not isinstance(value, dict) or value.keys() != keys
        or not isinstance(value["sha256"], str) or not _SHA256.fullmatch(value["sha256"])
        or with_path and (not isinstance(value["path"], str) or not value["path"])
    ):
        raise InputError(f"manifest {field} must contain {' and '.join(sorted(keys))}")


def verify(manifest, root: Path, artifact_sha256, model_id):
    """Return the sorted list of failed checks; an empty list means verified."""
    if not isinstance(manifest, dict) or manifest.get("schema_version") != SCHEMA_VERSION or type(manifest.get("schema_version")) is not int:
        raise InputError("manifest must use schema_version 1")
    if manifest.keys() - _FIELDS:
        raise InputError(f"manifest has unknown fields: {', '.join(sorted(manifest.keys() - _FIELDS))}")
    for field in ("candidate", "artifact", "behavior", "policy", "evidence", "report"):
        if field not in manifest:
            raise InputError(f"manifest is missing {field}")
    artifact = manifest["artifact"]
    _file_entry(artifact, "artifact", with_path=isinstance(artifact, dict) and "path" in artifact)
    behavior = manifest["behavior"]
    if not isinstance(behavior, dict) or behavior.keys() != {"model_id", "files"} or not isinstance(behavior["files"], dict) or not behavior["files"]:
        raise InputError("manifest behavior must contain model_id and files")
    for name, entry in behavior["files"].items():
        _file_entry(entry, f"behavior.{name}")
    for field in ("policy", "evidence", "report"):
        _file_entry(manifest[field], field)

    failures = []

    def check(field, entry):
        try:
            if digest_path(root / entry["path"]) != entry["sha256"]:
                failures.append(field)
        except (InputError, OSError):  # a deleted, replaced-by-symlink or unreadable file is a failed check
            failures.append(field)

    if "path" not in artifact and artifact_sha256 is None:
        raise InputError("the manifest records only an artifact digest; pass --artifact-digest for the artifact being deployed")
    if "path" in artifact:
        check("artifact", artifact)
    if artifact_sha256 is not None and artifact_sha256 != artifact["sha256"]:
        failures.append("artifact")
    for name, entry in sorted(behavior["files"].items()):
        check(f"behavior:{name}", entry)
    if model_id != behavior["model_id"]:
        failures.append("model_id")
    for field in ("policy", "evidence", "report"):
        check(field, manifest[field])
    try:
        report = json.loads((root / manifest["report"]["path"]).read_bytes())
    except (OSError, ValueError, RecursionError):
        report = None
    if not isinstance(report, dict) or report.get("decision") != "pass" or report.get("candidate") != manifest["candidate"]:
        failures.append("report_decision")
    elif any(report.get(f"{field}_sha256") != manifest[field]["sha256"] for field in ("policy", "evidence")):
        failures.append("report_bindings")
    owner = manifest.get("decision_owner")
    if not isinstance(owner, str) or not _ID.fullmatch(owner):
        failures.append("decision_owner")
    owners = manifest.get("operating_owners")
    if not isinstance(owners, dict) or owners.keys() != {"tech_lead", "sme_lead"} or any(
        not isinstance(value, str) or not _ID.fullmatch(value) for value in owners.values()
    ):
        failures.append("operating_owners")
    trigger = manifest.get("rollback_trigger")
    if not isinstance(trigger, str) or not trigger.strip() or len(trigger) > 500 or "\n" in trigger:
        failures.append("rollback_trigger")
    if manifest.get("rollout_mode") not in ROLLOUT_MODES:
        failures.append("rollout_mode")
    return sorted(set(failures))
