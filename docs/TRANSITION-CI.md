# Publication transition verification

The existing `validate-runtime-control` check now requires `validate-transition`
to succeed, and explicitly fails if that dependency fails, cancels or skips.
A green snapshot check alone is insufficient.
Both jobs run on hosted Windows. All explicit Git subprocesses use the runner's
absolute Git for Windows path, including the previous-contract reader.

## What is checked

A pull request compares its accepted `base.sha` deployment with the prospective
merged checkout. A main-branch push compares the event's `before` deployment
with `after`. Missing baselines, branch creation/deletion, force pushes,
noncanonical branches and mismatched checkout identities fail closed.

Each atomic publication may express at most one valid transition. Freeze,
Core promotion (frozen to frozen with epoch +1), and activation must remain
separate publications. Historical intermediate commits in one PR/push are not
evidence that a host ever observed a frozen deployment.

The transition implementation is imported from the exact Core commit named
by the **previously accepted** contract. The Core repository is resolved by its
stable numeric ID. Both documents are checked with that Core's bounded loader
and canonical contract validator before its existing transition function runs.
The candidate Core still receives the pre-existing exact-pin snapshot check.
No second transition state machine is maintained here. The candidate contract is read from its exact Git commit rather than the working tree; CI runs the bootstrap/check process with Python isolated mode to avoid candidate import-path shadowing.

## Target Instance preflight

Record **Publication PASS** against the checked Runtime-Control commit and
its exact Core pin. This result covers the publication transition. Before
advancing an accepted frozen promotion to its separate activation, validate
that exact Core against the target Instance using Core's existing
[offline split preflight](https://github.com/Combo-AI-Coder/learning-os-core/blob/557ddc695a1af3f53f506f4d4dfb92513fa2eb87/README.md#offline-validation-and-retained-evidence).

Use the accepted Runtime-Control snapshot, the Core snapshot at the pinned
numeric repository ID and full commit SHA, and an authorized target Instance
snapshot. Run the validator from the exact candidate Core. Supply the
host-trusted locator and resolver-verified snapshot provenance. Keep the
Instance inputs and diagnostic details in the authorized maintainer context.

```sh
python "$CORE_SNAPSHOT/scripts/validate_learning_os.py" --deployment \
  --control-snapshot "$CONTROL_SNAPSHOT" --core-snapshot "$CORE_SNAPSHOT" \
  --instance-snapshot "$INSTANCE_SNAPSHOT" --locator "$LOCATOR" --provenance "$PROVENANCE"
```

Check the candidate's `config/core.yaml`. Its top-level `schema_version` is
the Core contract version, and `manifest.release` is the product release.
For saved state, compare each state document's `schema_version` with
`manifest.supported_instance_state_schema_versions`.

Record the preflight result alongside the accepted Runtime-Control commit,
deployment epoch, exact Core SHA, and target Instance snapshot identity in the
maintainer record. **Preflight PASS** means the validator exited 0 for those
inputs. **Preflight FAIL** means stop before activation and inspect the error.
For `instance.state_schema_unsupported`, the diagnostic shows the file, its
schema version, and the candidate's supported versions. **Preflight unverified**
means an exact snapshot or trusted provenance is unavailable, or there is no
result for the current inputs. Stop before activation in that case too.

After an interrupted release, read back Runtime-Control's canonical ref and
verify the accepted commit, deployment ID, epoch, write state, and exact Core
pin. Confirm which phase was accepted (freeze, frozen promotion, or activation)
before retrying. If a frozen phase is accepted and preflight is unverified or
failed, keep writes frozen and use the existing reviewed recovery path. Host
admission, including the deployed write-policy check, still applies
independently of offline preflight.

## Local synthetic checks

Select an explicit Core checkout containing the current validator:

```sh
TRUSTED_CORE_ROOT=/path/to/core python -m unittest discover -s tests -v
```

These tests use synthetic deployment documents, including a schema-valid
active-to-active Core promotion that the former snapshot-only CI accepted.
The `check` CLI additionally verifies the actual validator checkout SHA against
the prior contract. Run `python ci/transition_gate.py --help` for its two phases.

To replay the handoff offline with the Core validator used above, run:

```sh
python -B tests/replay_release_compatibility.py /path/to/core
```

The synthetic frozen promotion passes publication validation. With the same
Instance snapshot, split preflight passes for the previous pin and fails for
the candidate at `learner/model.yaml` (state `0.3`, candidate supports `0.1`).

## Scope and compatibility

Baseline: Runtime-Control `9a3e3102f0de1856c26faca88d26d8b812554aff`, Core
`d1ab86a4d0192bcdbf5bed84405f07af401d848c` (2026-10-03). The gate relies on
repository workflow and branch protection and reviewer trust.

A future schema migration incompatible with the accepted Core requires an
explicit reviewed migration path rather than falling back to candidate
self-validation. If Core later provides a native publication validator, preserve
the independent accepted-base obligation when retiring this bootstrap adapter.
