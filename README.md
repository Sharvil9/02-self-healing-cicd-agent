# Self-Healing CI/CD Agent

This repository is building a security-conscious agent that will investigate
failed Python CI runs, propose minimal repairs, validate them in isolation, and
eventually create reviewable GitHub pull requests after verification.

Current milestone: M01 foundation.

The repository currently provides typed orchestration and isolation contracts,
a fail-closed default patch gate, a bounded state and budget ledger, tests, and
a controlled failing pytest fixture. It does not yet contain an LLM backend,
repair implementation, sandbox executor, GitHub integration, branch creation,
or pull-request creation.

## Requirements

- macOS, Linux, or Windows with Python 3.12 or newer;
- uv 0.13 or newer;
- Git for normal project work.

Docker is not required for M01. It is available on the development host and
will be evaluated as one layer of a future validator, not treated as a complete
security boundary.

## Local setup and checks

    uv sync --all-groups
    uv run pytest
    uv run ruff check .
    uv build

The expected result is a green root test suite, clean lint output, and a built
wheel plus source distribution.

## Controlled failing fixture

The fixture in fixtures/pytest-assertion-failure deliberately contains an
off-by-one defect. Run it independently:

    uv run --directory fixtures/pytest-assertion-failure --group dev pytest -q

This command is expected to exit with status 1 and name the failing
test_total_sums_all_values assertion. That failure is intentional evidence for
future repair-loop work.

For a command that confirms the expected failure while returning success only
when the fixture is actually red, run:

    uv run self-healing-ci baseline-fixture

The fixture is controlled development input. It is not evidence that executing
an arbitrary target repository in a controller is safe; the future agent must
validate target code in a separate isolated environment.

## Architecture and safety posture

The system is intentionally divided into a privileged controller, replaceable
model adapter, deterministic patch gate, and isolated validator. Logs,
repository contents, comments, generated patches, and model responses are
untrusted. The controller must never execute a target repository or give model
output direct command authority.

By default the patch gate allows only application source paths below src/ and
rejects tests, workflows, build and dependency metadata, documentation,
fixtures, and Git internals. It is a gate on declared paths, not a diff parser
or executor; a future validator must compare it against the actual changed
files before verification.

See SPEC.md for the full contract and threat boundaries, AGENTS.md for
operating rules, and PLAN.md for evidence and the next milestone.

## Status and limitations

Implemented: foundation contracts, tests, and controlled fixture.

Tested and verified: the root suite passed 17 tests; Ruff passed; wheel and
source distributions built; and the fixture produced its intentional pytest
failure. Exact commands and outcomes are recorded in PLAN.md.

Blocked or intentionally deferred: genuine model inference, isolated
target-repository execution, GitHub APIs, workflow webhook validation, branch
creation, pull requests, and any claim of autonomous remediation.
