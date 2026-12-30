"""Offline workflow-splicing checks; no real deployment, GitHub, or runner."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/validate.yml").read_text(encoding="utf-8"))
JOBS = WORKFLOW["jobs"]
CORE_ID = 1343815302
CONTROL_ID = "1343816194"
PIN = "a" * 40
URL = "https://github.com/fixture/core.git"


def step(job, name):
    return next(s for s in JOBS[job]["steps"] if s.get("name") == name)


def execute(job, name):
    source = step(job, name)
    assert source["shell"] == 'python -I "{0}"'
    exec(compile(source["run"], name, "exec"), {})


GIT = "C:/Program Files/Git/cmd/git.exe"


class WindowsWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="los-ci-fiction-")))
        self.env = {"TRUSTED_GIT_EXE": GIT, "RUNNER_TEMP": str(self.root / "runner temp"), "GITHUB_API_TOKEN": "synthetic",
                    "GITHUB_REPOSITORY_ID": CONTROL_ID, "TRUSTED_SELF_REPOSITORY_ID": CONTROL_ID,
                    "TRUSTED_CORE_REPOSITORY_ID": str(CORE_ID), "BASELINE_CORE_COMMIT": PIN,
                    "GITHUB_EVENT_NAME": "pull_request", "GITHUB_EVENT_PATH": str(self.root / "event.json"),
                    "GITHUB_SHA": "b" * 40, "GITHUB_OUTPUT": str(self.root / "step-output")}
        self.enterContext(patch.dict(os.environ, self.env, clear=True))

    def test_workflow_contract_and_all_inline_python_compile(self):
        self.assertEqual(WORKFLOW["env"]["TRUSTED_GIT_EXE"], GIT)
        self.assertEqual(set(JOBS), {"validate-runtime-control", "validate-transition"})
        self.assertEqual(WORKFLOW.get("on", WORKFLOW.get(True)),
                         {"push": {"branches": ["main"]}, "pull_request": None})
        self.assertEqual(WORKFLOW["permissions"], {"contents": "read"})
        self.assertEqual(JOBS["validate-runtime-control"]["needs"], "validate-transition")
        self.assertEqual(JOBS["validate-runtime-control"]["if"], "${{ always() }}")
        for job in JOBS.values():
            self.assertEqual(job["runs-on"], "windows-latest")
            checkout = next(s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout@"))
            self.assertFalse(checkout["with"]["persist-credentials"])
            setup, = [s for s in job["steps"] if s.get("uses", "").startswith("actions/setup-python@")]
            self.assertEqual(setup["with"]["python-version"], "3.14")
            self.assertLess(job["steps"].index(setup), next(
                i for i, s in enumerate(job["steps"])
                if "python" in s.get("shell", "") or "python" in s.get("run", "")
            ))
            for s in job["steps"]:
                if s.get("shell") == 'python -I "{0}"':
                    compile(s["run"], s["name"], "exec")
                    self.assertNotIn('["git",', s["run"])
                    if '"rev-parse"' in s["run"]:
                        self.assertIn('os.environ["TRUSTED_GIT_EXE"]', s["run"])
        checkout = JOBS["validate-transition"]["steps"][0]
        self.assertEqual(checkout["with"]["fetch-depth"], 0)

    def test_exact_core_fetch_arguments_for_both_gates_and_wrong_identity(self):
        for job, name, folder in (
            ("validate-runtime-control", "Resolve and fetch exact Core by stable repository ID", "learning-os-core"),
            ("validate-transition", "Fetch the previously accepted validator by numeric identity and exact pin", "baseline-core"),
        ):
            target = str(Path(self.env["RUNNER_TEMP"]) / folder)
            for returned_id, returned_sha, success in ((CORE_ID, PIN, True), (CORE_ID + 1, PIN, False),
                                                       (CORE_ID, "c" * 40, False)):
                with self.subTest(job=job, returned_id=returned_id, returned_sha=returned_sha):
                    fake_doc = json.dumps({"core": {"repository_id": CORE_ID, "commit": PIN}})
                    provider = io.BytesIO(json.dumps({"id": returned_id, "clone_url": URL}).encode())
                    with (patch.object(Path, "read_text", return_value=fake_doc),
                          patch("urllib.request.urlopen", return_value=provider) as request,
                          patch.object(subprocess, "run") as run,
                          patch.object(subprocess, "check_output", return_value=returned_sha + "\n") as head):
                        if success:
                            execute(job, name)
                        else:
                            with self.assertRaises(SystemExit):
                                execute(job, name)
                        self.assertEqual(request.call_args.args[0].full_url, f"https://api.github.com/repositories/{CORE_ID}")
                        self.assertEqual(request.call_args.kwargs["timeout"], 30)
                        if returned_id != CORE_ID:
                            run.assert_not_called()
                            head.assert_not_called()
                        else:
                            self.assertEqual([c.args[0] for c in run.call_args_list], [
                                [GIT, "init", target],
                                [GIT, "-C", target, "remote", "add", "origin", URL],
                                [GIT, "-C", target, "fetch", "--depth", "1", "origin", PIN],
                                [GIT, "-C", target, "checkout", "--detach", "FETCH_HEAD"],
                            ])
                            self.assertTrue(all(c.kwargs == {"check": True} for c in run.call_args_list))
                            head.assert_called_once_with([GIT, "-C", target, "rev-parse", "HEAD"], text=True)

    def test_prior_gate_rejects_bad_clone_url_before_git(self):
        provider = io.BytesIO(json.dumps({"id": CORE_ID, "clone_url": "file:///fixture"}).encode())
        with (patch("urllib.request.urlopen", return_value=provider),
              patch.object(subprocess, "run") as run):
            with self.assertRaises(SystemExit):
                execute("validate-transition", "Fetch the previously accepted validator by numeric identity and exact pin")
            run.assert_not_called()

    def test_prepare_identity_failure_and_exact_output(self):
        name = "Recover accepted baseline from the event, not PR-controlled fields"
        with patch.object(subprocess, "check_output", return_value=f"core_commit={PIN}\n") as run:
            with patch.dict(os.environ, GITHUB_REPOSITORY_ID="wrong"):
                with self.assertRaises(SystemExit):
                    execute("validate-transition", name)
            run.assert_not_called()
            self.assertFalse(Path(self.env["GITHUB_OUTPUT"]).exists())
            execute("validate-transition", name)
            args = run.call_args.args[0]
            self.assertEqual(args, [sys.executable, "-I", "ci/transition_gate.py", "prepare", "--event-name", "pull_request",
                "--event-path", self.env["GITHUB_EVENT_PATH"], "--current-sha", self.env["GITHUB_SHA"],
                "--previous-out", str(Path(self.env["RUNNER_TEMP"]) / "previous-deployment.yaml")])
            self.assertEqual(Path(self.env["GITHUB_OUTPUT"]).read_bytes(), f"core_commit={PIN}\n".encode())

    def test_transition_check_preserves_argument_boundaries_and_failure(self):
        name = "Enforce one valid transition per publication using the accepted Core"
        with patch.object(subprocess, "run", side_effect=subprocess.CalledProcessError(1, "fixture")) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                execute("validate-transition", name)
            self.assertEqual(run.call_args.args[0], [sys.executable, "-I", "ci/transition_gate.py", "check",
                "--previous", str(Path(self.env["RUNNER_TEMP"]) / "previous-deployment.yaml"),
                "--current-sha", self.env["GITHUB_SHA"],
                "--trusted-core-root", str(Path(self.env["RUNNER_TEMP"]) / "baseline-core")])
            self.assertEqual(run.call_args.kwargs, {"check": True})
