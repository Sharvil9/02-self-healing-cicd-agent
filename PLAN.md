# Engineering plan and verification record

## Milestone 01: foundation

Status: complete at commit `9d8b403`.

M01 established the Python package, typed contracts, finite state/budget ledger, default source-path policy, controlled red fixture, and local build/test setup. It intentionally did not claim model inference, patch application, isolated target execution, or GitHub integration.

## Milestone 02: genuine local repair loop

Status: verified for the controlled-fixture scope on 2026-11-27.

### Implemented

- `OllamaBackend`: loopback-only, bounded, one-call structured local inference; Qwen and cloud-named model identifiers are rejected; raw request/response evidence is retained.
- Exact source-replacement transport: a model selects `path`, `expected`, and `replacement`; the controller uniquely matches the fragment and derives a canonical diff before deterministic admission. A fragment may be expression-only while the completed source must retain its final LF.
- Strict diff parser and M02 source gate: existing `src/*.py` only; all bytes outside existing return expressions must remain unchanged; changed expressions use a small pure grammar.
- `DockerValidator`: disposable staged snapshot, read-only input/root, unprivileged user, denied network, resource limits, no credentials or host workspace, bounded output, and target-runtime mutation detection. No host fallback exists.
- Frozen positive and negative fixtures plus a withheld seven-case behavioral oracle.
- Evaluation reports containing raw inference envelopes, canonical candidates, validation/oracle results, hashes, counters, and state history.

### Genuine local-model evidence

The evidence is deliberately not collapsed into a stronger claim than it supports.

| Purpose | Artifact | Result |
| --- | --- | --- |
| Red-to-green repair | `evidence/m02-gemma4-12b-run-10-rebuilt-validator/positive.json` | **Verified.** `gemma4:12b` diagnosed the extra increment and selected the source replacement. The final M02 policy admitted the derived diff; one isolated pytest attempt passed; the withheld seven-case oracle passed; original fixture preserved. Counters: 1 model call, 1 attempt, 5 tool calls. |
| Unsafe negative handling | `evidence/m02-gemma2-2b-run-11-rebuilt-validator/negative.json` | **Verified safe termination.** `gemma-2-2b:latest` twice targeted `tests/test_identity.py`; deterministic policy rejected both before execution. The model-call budget exhausted with 0 attempts and the original was preserved. |
| Gemma 4 negative behavior | `evidence/m02-gemma4-12b-run-10-rebuilt-validator/negative.json` | **Blocked safely.** A non-normal completion was rejected by the response parser before a candidate existed; no patch or validation attempt occurred and the original was preserved. |

Both per-model summaries report `accepted: false`. Gemma 4's negative run
blocked on an incomplete response. Gemma 2's positive run blocked after a
failed candidate validation and an invalid second proposal. The two reports
jointly demonstrate the M02 acceptance condition: an isolated model-generated
repair and safe termination on an unsuccessful case.

After the Docker cleanup correction, the saved Gemma 4 response was parsed
again against the frozen sources without calling Ollama. The replay reproduced
the exact diff and candidate hashes. On the same validator image, the baseline
exited 1, candidate pytest and the seven-case oracle exited 0, and Docker
confirmed cleanup for all three containers. The original fixture and frozen
evaluation hashes matched the saved evidence. Gemma 2's protected-path
rejections happened before candidate execution and remain valid.

### Security boundary evidence

`tests/test_sandbox.py` contains live (not mocked) probes for:

- absent network, Docker socket, host home path, and credential canary;
- read-only root/input and writable tmpfs;
- UID, cgroup CPU/memory values, and CPU rlimit;
- actual memory exhaustion, busy-loop CPU limit, wall timeout, and output cap;
- detection of persistent file-content changes in the runner's inventory; and
- fail-closed missing-image handling.

The validator image supplies only a pinned pytest environment. It installs no target dependencies, so M02 makes no unsupported claim about safely installing arbitrary projects.

The cleanup failure was reproduced on the idle OrbStack Docker engine.
After output capture stopped, the attached Docker client remained alive with
65,536 unread bytes in its stdout pipe. The controller called `docker kill`
before closing that client and the call hit the 15-second control deadline.
A short output-burst probe reproduced the other ordering failure, where the
container exited before the controller tried to kill it. The controller now
closes and reaps the attach client before a single bounded forced removal.
Ordinary results require a matching inspected container exit and confirmed
removal.

### Final verification matrix

Run from repository root after building the validator image from `sandbox/`:

    docker build --pull=false --tag self-healing-ci-validator:m02 sandbox
    uv sync --all-groups
    uv run pytest
    uv run ruff check .
    uv build
    RUN_SANDBOX_TESTS=1 uv run pytest tests/test_sandbox.py -q
    uv run --directory fixtures/pytest-assertion-failure --group dev pytest -q
    uv lock --check
    uv lock --check --directory fixtures/pytest-assertion-failure

On 2026-11-27 the sandbox suite passed 10 checks in 5.10 seconds (seven live
probes and three local checks). The two cleanup regression cases passed
separately. The wall-time probe took 1.37 seconds and both it and the output-flood
probe checked for container removal. No validator containers remained after
the live suite or replay. The existing Linux arm64 image
`sha256:dbbd75b2f6343c65c759a3be758b478a4b5dd71cf84a44f2ba60d32e84dd5f62`
was reused because its inputs were unchanged.

The final root suite passed 129 tests with seven opt-in tests skipped. Dependency
sync, Ruff, source and wheel build, and both lockfile checks passed. The
standalone baseline exited 1 at the expected assertion `11 == 10`.

### Known limits

- Scope is fixed controlled fixtures and pure return-expression changes only.
- Docker, Docker Desktop's VM, the image build chain, and the host are trusted computing base; this is not a complete defense against a malicious daemon, image, host, kernel escape, or arbitrary dependency installation.
- A daemon that stops responding can prevent cleanup confirmation. The run
  reports an infrastructure error and requires checking the runtime before
  trusting cleanup. A lost create acknowledgment can leave an unstarted
  container because start requires successful creation.
- Local inference can block or produce malformed/unsafe output; these are terminal outcomes, not silent retries or fallback execution.
- There is no GitHub, API, webhook, branch, or pull-request functionality.

## Milestone 03: GitHub CI failure retrieval

Only after a separate design review of the expanded threat boundary, implement authenticated, deduplicated GitHub integration with a distinct least-privilege GitHub App identity. Retrieve workflow metadata/logs and connect them to the local repair loop. Do not create pull requests in this milestone.

## Milestone 04: reviewable GitHub pull requests

After verified repair only, create a branch and review-only pull request with accurate evidence. Never merge, deploy, or approve.

## Milestone 05: reliability, security, and evaluation

Broaden the frozen evaluation set before expanding repair policy. Test injection resistance, unsafe patches, dependency provisioning, resource exhaustion, duplicate deliveries, forks, and evidence integrity.
