# Current capabilities

Self-Healing CI/CD Agent investigates failures in authorized Python pytest
workflows, applies narrowly scoped repairs to disposable candidates, and can
publish verified changes as reviewable pull requests.

## Demonstrated workflows

| Workflow | Evidence |
| --- | --- |
| `repair-github` | Read-only GitHub Actions intake, isolated failure reproduction, and a K2 repair that passed protected tests after execution feedback. |
| `publish-github` | A scoped GitHub App published a verified repair. GitHub Actions passed on the repair branch, and checkpoint replay returned the existing PR without a write. |
| `watch-github` and `auto-github` | The worker discovered an approved failed push, queued it in SQLite, repaired two authorized files, and opened one PR. OrbStack and repair-branch GitHub Actions both passed. |

These live demonstrations used an authorized private repository.
[Measured results](PLAN.md#milestone-06-reproduction-and-final-demonstration)

## Implemented workspace features

- `investigate` gives the model bounded source retrieval, history, diffs, and
  isolated pytest diagnostics. Its V2.1 acceptance record includes a
  successful isolated replay of model-generated edits. [V2.1 evidence](PLAN.md#version-21-model-directed-investigation)
- `engineer` uses numbered candidate revisions and typed actions. Its scope
  covers coordinated Python source changes under approved prefixes, including
  file creation or deletion when explicitly authorized. Protected tests stay
  unchanged, and workspace publication requires a separate approved oracle.
- K2 provides historical V2.2 evaluation evidence. The pinned GPT-OSS-20B
  backend completed a guarded Harmony action smoke test with 8K context,
  12 Metal layers and a host KV cache. The frozen repair trial ended at an
  inference deadline before a candidate was produced. The subsequent
  direct repair diagnostic stopped at the host memory watchdog during
  its first request.
  V2.2 autonomous repair acceptance remains open, and V2.3 stays gated.
  [V2.2 evidence](PLAN.md#version-22-revisioned-engineering-workspace)

## Operating boundaries

The controller owns patch policy, sandbox commands, and resource budgets.
Candidate code runs in the pinned Docker validator with network access denied.
Model weights, credentials, and private evidence belong outside Git.
Publication requires a reviewed repository and workflow, a fresh base, and
scoped App credentials. The owner reviews and merges any resulting PR.

Target verification is limited to approved pytest workflows. Standalone
linting, dependency resolution, lockfile or workflow edits, and package-build
repair remain outside the supported target scope. [Specification](SPEC.md)

Repository CI runs locked sync, pytest, Ruff, and package builds. Live Docker
enforcement and local model evaluation are separate opt-in checks.
[CI workflow](.github/workflows/ci.yml) ·
[Verified hosted run](https://github.com/Sharvil9/02-self-healing-cicd-agent/actions/runs/46934681270) ·
[Local checks and sandbox opt-in](README.md#local-setup-and-checks)
