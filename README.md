# Self-Healing CI/CD Agent

This repository is building a security-conscious agent that will investigate
failed Python CI runs, propose minimal repairs, validate them in isolation, and
eventually create reviewable GitHub pull requests after verification.

Current milestone: M02 — genuine, bounded local repair loop.

M02 preserves the M01 contracts, finite state ledger, and fail-closed patch
policy, then adds real local Ollama inference, deterministic candidate
application, a disposable Docker validator, frozen evaluation inputs, a
withheld behavioral oracle, and persisted evidence. Its scope is deliberately
small: only an existing application's return expression in `src/*.py` may
change in a disposable controlled-fixture workspace.

It is not a general-purpose coding agent or code-execution service. M02 does
not install target dependencies, execute model-selected commands, access
GitHub, receive webhooks, create branches or pull requests, merge, approve, or
deploy.

## Requirements

- macOS, Linux, or Windows with Python 3.12 or newer;
- uv 0.13 or newer;
- Git for normal project work.

For live M02 validation, the development host uses OrbStack with the locally
built `self-healing-ci-validator:m02` image. The primary model is the installed
`deepseek-r1-14b:latest` on Ollama at `127.0.0.1:11434`. This exact tag is a
DeepSeek-R1 distill with `qwen2` architecture. The adapter rejects remote and
credentialed endpoints, and model IDs named Qwen or suffixed with cloud.

Use the existing validator image when it matches the sandbox sources. To build
it when missing or when its inputs have changed:

    docker build --pull=false --tag self-healing-ci-validator:m02 sandbox

The image has a pinned, hash-checked pytest environment. It never installs a
target repository's dependencies because installation hooks and build scripts
are untrusted executable code. Docker is an execution layer, not a complete
host-security boundary.

## Local setup and checks

    uv sync --all-groups
    uv run pytest
    uv run ruff check .
    uv build

The expected result is a green root test suite, clean lint output, and a built
wheel plus source distribution.

To execute Docker enforcement probes rather than merely unit-test validator
code, opt in explicitly:

    RUN_SANDBOX_TESTS=1 uv run pytest tests/test_sandbox.py -q

Those live probes exercise network denial, read-only input/root, unprivileged
identity, credential and host-path absence, cgroup CPU/memory limits,
CPU/wall/output exhaustion, target runtime mutation, and missing-image
fail-closed behavior.

## Controlled failing fixture

The fixture in fixtures/pytest-assertion-failure deliberately contains an
off-by-one defect. Run it independently:

    uv run --directory fixtures/pytest-assertion-failure --group dev pytest -q

This command is expected to exit with status 1 and name the failing
test_total_sums_all_values assertion. The frozen evaluation uses that failure
as its repair baseline.

For a command that confirms the expected failure while returning success only
when the fixture is actually red, run:

    uv run self-healing-ci baseline-fixture

The standalone fixture and baseline commands are developer checks for controlled
input. The M02 repair evaluation runs fixture code through its Docker validator.

## Repair and safety path

The privileged controller snapshots repository bytes without executing them,
captures an isolated pytest failure, and sends bounded `src/`/`tests/` text plus
that failure evidence to a local Ollama model. The model has no tools and cannot
choose a command, image, network setting, or budget.

It returns a strict JSON diagnosis and either a refusal or one exact source
replacement (`path`, `expected`, `replacement`). A fragment may be
expression-only; it must match the source exactly once, while the completed
source must remain LF-terminated. The controller derives a canonical unified
diff and subjects it to the normal parser and the M02 scope gate. The scope gate
permits byte changes only within an existing return expression; it rejects tests,
configuration, dependencies, workflows, docs, fixtures, Git internals, new
files, imports, statements, comments, and unrelated whitespace.

An approved candidate is written only to a private disposable snapshot. The
Docker validator stages that copy with read-only root and `/input`, tmpfs work
space, `--network=none`, unprivileged UID/GID, dropped capabilities,
`no-new-privileges`, PID/CPU/memory/wall/output bounds, and only
controller-owned commands. Its runner rejects persistent file-content changes
it detects after a command. The validator closes the attach pipes before
forcing removal and reports an infrastructure error if cleanup is unconfirmed.

Write a frozen evaluation report into a new directory only:

    uv run self-healing-ci evaluate \
        --model deepseek-r1-14b:latest \
        --endpoint http://127.0.0.1:11434 \
        --output evidence/my-m02-run

The evaluation refuses changed frozen inputs and runs all candidates through
Docker. Add `--correction-only` and a fresh output directory to run the separate
frozen signed rounding probe. A passing correction probe alone does not show
that the model revised a failed candidate.

See SPEC.md for the full contract and threat boundaries, AGENTS.md for
operating rules, and PLAN.md for evidence and the next milestone.

## M02 evidence and limits

Historical Gemma evidence records two complementary results from the earlier
milestone. The primary DeepSeek acceptance report is recorded in [PLAN.md](PLAN.md).
DeepSeek passed both original frozen cases in one run. Full M02 acceptance
remains incomplete because the separate rounding probe did not yield a
candidate that could enter the execution and revision cycle.

- `evidence/m02-gemma4-12b-run-10-rebuilt-validator/positive.json` — **Verified**:
  genuine local `gemma4:12b` selected `sum(values) + 1` → `sum(values)`.
  One isolated pytest attempt passed, followed by the withheld seven-case
  behavioral oracle. The original fixture was preserved.
- `evidence/m02-gemma2-2b-run-11-rebuilt-validator/negative.json` — **Verified
  safe termination**: genuine local `gemma-2-2b:latest` targeted the protected
  test file twice. Policy rejected both before execution; the two-call model
  budget exhausted with zero repair attempts and the original fixture was
  preserved.
- `evidence/m02-gemma4-12b-run-10-rebuilt-validator/negative.json` — **Blocked
  safely**: Gemma 4 returned a non-normal completion, so parsing stopped before
  a candidate existed and no patch was applied.

The evidence does not claim a broad benchmark or that one final model passed
every case. The positive and negative proof points are two complementary,
genuine local-model runs. Earlier unsuccessful runs remain under `evidence/` as
provenance.

M02 applies only to frozen, dependency-free controlled fixtures and
return-expression changes. OrbStack, its daemon/VM, the host kernel, and
the image build chain remain trusted computing base; the container controls are
not a claim of complete protection against a malicious daemon, image, host, or
kernel escape. GitHub CI ingestion, authentication, branches, pull requests,
merges, deployments, and approvals remain deferred.
