# Engineering plan

## Milestone 01: Environment, specification, and foundation

Status: complete and locally verified on 2026-11-04.

Planned and implemented scope:

- [x] Confirm this is an empty, initialized local repository with no remote.
- [x] Inspect development hardware, runtimes, network reachability, Docker,
  local model tooling, and GitHub CLI availability.
- [x] Record the trust, execution, model, and GitHub boundaries in AGENTS.md
  and SPEC.md.
- [x] Add a standard Python package, deterministic state machine, bounded
  budget ledger, patch safety gate, isolation contracts, and adapter protocols.
- [x] Add unit tests for the foundational behavior.
- [x] Add an independently runnable, intentionally failing pytest fixture and
  a root-suite assertion that confirms it is actually red.
- [x] Install the declared development dependencies and run the full local
  verification matrix.
- [x] Record exact results below and create a local milestone commit.

## M01 environment facts observed on 2026-11-04

- Host: macOS 27.0.1, arm64, 24 GiB physical memory, and 439 GiB free space on
  the working volume.
- Python: 3.14.7. Tooling: uv 0.13.0, Git 2.55.0, GitHub CLI 2.96.0.
- Docker daemon: available, Linux arm64 overlay filesystem. sandbox-exec is
  present.
- Local model tooling: Ollama and llama-cli binaries are installed, but the
  Ollama server was not running at inspection time. No model was downloaded or
  started for M01.
- Network: a read-only request to the GitHub API returned HTTP 200.
- GitHub CLI: authenticated with a broad developer token. It will not be used
  as this product's runtime identity.

## M01 verification record

All commands below ran from the repository root on 2026-11-04.

| Command | Observed result | Verification meaning |
| --- | --- | --- |
| uv sync --all-groups | Exit 0; created the local virtual environment and resolved 8 packages. | Declared root development environment installs on Python 3.14.7. |
| uv run pytest | Exit 0; 17 passed in 0.22 seconds. | Contracts, patch policy, sandbox defaults, state budgets, and the controlled-fixture wrapper behave as tested. |
| uv run ruff check . | Exit 0; All checks passed. | Tracked Python sources and tests pass the configured lint rules. |
| uv build | Exit 0; built self_healing_ci_agent-0.1.0.tar.gz and self_healing_ci_agent-0.1.0-py3-none-any.whl. | Source distribution and wheel build successfully. |
| uv run --directory fixtures/pytest-assertion-failure --group dev pytest -q | Exit 1 as expected; 1 failed in 0.01 seconds at test_total_sums_all_values with assert 11 == 10. | The frozen fixture is genuinely red through actual pytest execution. |
| uv run self-healing-ci baseline-fixture | Exit 0 after reporting the expected fixture failure and its observed exit 1. | The root developer tool distinguishes the intended red fixture from an unexpected pass or unrelated collection error. |
| uv lock --check and uv lock --check --directory fixtures/pytest-assertion-failure | Both exit 0. | Root and fixture lock files are current. |

Not verified in M01: a model backend, autonomous diagnosis or repair,
application of a candidate patch, isolation implementation, GitHub Actions
retrieval, webhook validation, GitHub branch or pull-request creation, or a
real end-to-end CI remediation.

## Milestone 02: Local AI repair loop

Gate: retain the frozen M01 fixture and add a negative fixture before any
success claim.

1. Evaluate a genuine supported local coding model on controlled failure cases.
2. Implement a replaceable model adapter that returns strictly parsed
   diagnostics and patch proposals.
3. Build and verify an actual isolated validator; document any remaining
   isolation limitations rather than relying on Docker branding.
4. Apply only policy-approved candidate patches in an isolated writable
   overlay, run fixed verification commands, and collect evidence.
5. Demonstrate one genuine, bounded repair and one correct rejection without
   modifying tests or weakening checks.

## Milestone 03: GitHub CI failure retrieval

Implement authenticated, deduplicated GitHub integration using a separate
least-privilege identity. Retrieve genuine workflow metadata and logs, then
connect those inputs to the local repair loop. No PR creation is included.

## Milestone 04: Reviewable GitHub pull requests

After verified repair only, create a branch and review-only pull request with
an accurate explanation and test evidence. Never merge, deploy, or approve.

## Milestone 05: Reliability, security, and evaluation

Freeze a representative evaluation set. Test injection resistance, unsafe
patch rejection, retry and resource exhaustion, duplicate events, fork
handling, and evidence quality. Report successes, failures, runtime, and
limitations without cherry-picking.

## Milestone 06: End-to-end demonstration

Demonstrate a real GitHub Actions failure through verified repair to a
human-reviewable pull request, with reproducible evidence and no claim beyond
what was observed.
