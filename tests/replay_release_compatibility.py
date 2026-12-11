"""Opt-in synthetic replay of publication validation and Instance preflight."""

import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
PREVIOUS_CORE_SHA = "a" * 40
CANDIDATE_CORE_SHA = "b" * 40
INSTANCE_ID = 9000000199


def write_yaml(root, relative, document):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(document), encoding="utf-8", newline="\n")


def core_fixture(root, supported_versions):
    write_yaml(root, "config/core.yaml", {
        "schema_version": "0.4", "document_type": "core_config",
        "product": {"id": "learning-os"},
        "manifest": {"release": "0.4.0",
                     "supported_instance_state_schema_versions": supported_versions,
                     "runtime_session_write_policy_fingerprint": "9" * 64},
        "time": {"timestamp_format": "iso8601", "require_reliable_source": True},
        "governance": {"core_mutation": {"model": "pull_request_required"}},
        "domains": {"reusable_bases": ["synthetic"]},
    })
    write_yaml(root, "domains/synthetic/curriculum.yaml", {
        "document_type": "curriculum", "domain": {"id": "synthetic"},
    })
    (root / "README.md").write_text("# Synthetic Core\n", encoding="utf-8", newline="\n")


def replay(root, validator_root):
    from ci.transition_gate import TRUSTED_CONTROL_ID, TRUSTED_CORE_ID, validate_pair

    previous = {
        "schema_version": "0.4", "document_type": "deployment_binding",
        "updated_at": "2026-01-01T00:00:00Z",
        "deployment": {"id": "dep-audit", "topology": "split", "epoch": 7, "write_state": "frozen"},
        "core": {"repository_id": TRUSTED_CORE_ID, "commit": PREVIOUS_CORE_SHA},
    }
    candidate = dict(previous, deployment=dict(previous["deployment"], epoch=8),
                     core=dict(previous["core"], commit=CANDIDATE_CORE_SHA))
    validate_pair(yaml.safe_dump(previous), yaml.safe_dump(candidate))
    print(f"Publication PASS for synthetic frozen promotion to {CANDIDATE_CORE_SHA}")

    instance = root / "instance"
    write_yaml(instance, "config/instance.yaml", {
        "schema_version": "0.4", "document_type": "instance_config",
        "product": {"id": "learning-os"}, "instance": {"display_timezone": "UTC"},
    })
    (instance / "README.md").write_text("# Synthetic Instance\n", encoding="utf-8", newline="\n")
    write_yaml(instance, "learner/model.yaml", {
        "schema_version": "0.3", "document_type": "learner_model", "working_style": {},
    })
    write_yaml(root, "locator.yaml", {"runtime_control": {"repository_id": TRUSTED_CONTROL_ID},
                                     "instance": {"repository_id": INSTANCE_ID}})

    for label, contract, versions, provenance_sha, expected_error in (
        ("previous", previous, ["0.1", "0.3"], PREVIOUS_CORE_SHA, None),
        ("candidate", candidate, ["0.1"], CANDIDATE_CORE_SHA,
         "instance.state_schema_unsupported learner/model.yaml: state schema_version '0.3' "
         "not in Core supported_instance_state_schema_versions ['0.1']"),
        ("wrong provenance", candidate, ["0.1"], PREVIOUS_CORE_SHA, "deployment.core_commit_mismatch"),
    ):
        # Fixture SHAs model provenance. Both snapshots use the same exact Core validator code.
        core = root / "core"
        control = root / "control"
        core_fixture(core, versions)
        write_yaml(control, "deployment.yaml", contract)
        write_yaml(root, "provenance.yaml", {
            "control": {"repository_id": TRUSTED_CONTROL_ID},
            "core": {"repository_id": TRUSTED_CORE_ID, "commit_sha": provenance_sha},
            "instance": {"repository_id": INSTANCE_ID, "commit_sha": "3" * 40},
        })
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(validator_root / "scripts/validate_learning_os.py"),
             "--deployment", "--control-snapshot", str(control), "--core-snapshot", str(core),
             "--instance-snapshot", str(instance), "--locator", str(root / "locator.yaml"),
             "--provenance", str(root / "provenance.yaml")],
            capture_output=True, encoding="utf-8", timeout=20,
        )
        print(f"{label} preflight (exit {result.returncode})\n{result.stdout}{result.stderr}", end="")
        errors = [line for line in result.stdout.splitlines() if line.startswith("ERROR")]
        if expected_error is None:
            if result.returncode != 0 or errors:
                raise AssertionError(f"{label} should pass preflight")
        elif result.returncode != 1 or len(errors) != 1 or expected_error not in errors[0]:
            raise AssertionError(f"{label} should report only {expected_error}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("core", type=Path, help="Core snapshot providing the V0.4 validator")
    validator_root = parser.parse_args().core.resolve()
    sys.path[:0] = [str(ROOT), str(validator_root)]
    with tempfile.TemporaryDirectory(prefix="release-preflight-", dir=ROOT) as directory:
        replay(Path(directory), validator_root)
