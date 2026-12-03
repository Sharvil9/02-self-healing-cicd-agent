# Self-Healing CI/CD Agent

[Current capabilities and verification status](CAPABILITIES.md)

This agent investigates failed Python CI runs, proposes minimal repairs, and
validates them in isolation. M03 demonstrated read-only GitHub Actions intake
and a genuine K2-Horizon repair on an authorized private repository. M04
demonstrated App-authenticated publication of a verified repair, passing
GitHub Actions on the repair branch, and checkpoint replay with zero writes.
M05 demonstrated automatic detection, repair and publication of a genuine
two-file K2 repair. The resulting pull request passed GitHub Actions.
[Measured demonstration results](PLAN.md#milestone-06-reproduction-and-final-demonstration)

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

For live validation, the development host uses OrbStack with the locally
built `self-healing-ci-validator:m02` image. The original Ollama evidence used
`deepseek-r1-14b:latest`, a Qwen-derived distill that is excluded from new
evaluation. The Muse pilot uses a checksum-pinned local GGUF and a task-owned
llama.cpp Metal process. Model weights stay outside Git.

Use the existing validator image when it matches the sandbox sources. To build
it when missing or when its inputs have changed:

    docker build --pull=false --tag self-healing-ci-validator:m02 sandbox

The image has a pinned, hash-checked pytest environment. It never installs a
target repository's dependencies because installation hooks and build scripts
are untrusted executable code. Docker is an execution layer, not a complete
host-security boundary.

## Local setup and checks

    uv sync --locked --all-groups
    uv run --locked pytest
    uv run --locked ruff check .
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

Run the compatibility probe with the existing verified GGUF. It starts at 4K
and progresses only after a correct structured answer under normal memory
pressure. Use a fresh output path.

    uv run python evaluation/probe_muse.py \
        --server /opt/homebrew/bin/llama-server \
        --artifact /path/to/Muse-Glimmer-30B-KQuant-17GB-Q4_K_M.gguf \
        --output /path/to/new-context-report.jsonl

After passing the compatibility gate, use `evaluation/run_muse_repair.py` with
the same runtime and artifact inputs, a fresh output directory and
`--partition core`, `development` or `held-out`. Held-out inputs are frozen
separately from the original M02 cases. The evaluator checks fixture and
oracle hashes and writes per-case results. Run development before held-out
inference. [Pilot contract](evaluation/pilot/README.md)

For K2, use the verified IFM Q8_0 GGUF with a native build containing the
low- and medium-effort parser fix, such as llama.cpp b12823. The context
probe uses a separate owned process for each tier. A fresh output file
retains each trial, including failures.

    uv run python evaluation/probe_k2.py \
        --server /path/to/b12823/llama-server \
        --artifact /path/to/K2-Horizon-7B-Q8_0.gguf \
        --output /path/to/new-k2-contexts.jsonl

After compatibility testing, pass `--k2-profile common --partition all` to
`evaluation/run_muse_repair.py` to evaluate the four pilot cases and two
M02 regressions in one session. `--k2-interface` checks the native chat
template, parses a synthetic tool call without dispatching it, and checks
that disconnecting an active request releases the slot. The optimized
profile uses high effort and a measured context of 16K or larger. Both
profiles have hard per-call limits and keep evaluation separate from M03.

See SPEC.md for the full contract and threat boundaries, AGENTS.md for
operating rules, and PLAN.md for evidence and the next milestone.

## Manual GitHub Actions intake

### Owner action required for a live run

The owner first needs to identify one repository by its exact `OWNER/REPO`
and numeric repository ID. Install a dedicated GitHub App on that repository
with repository permissions **Actions: Read** and **Contents: Read**. GitHub
supplies Metadata read access. Use an App ID and installation ID, and keep
the generated RSA PEM key in a caller-owned file outside this checkout
with mode `0600`. The controller uses local OpenSSL for RSA signing.
Configure these local environment variables:

- `GITHUB_APP_ALLOWED_REPOSITORY` and `GITHUB_APP_ALLOWED_REPOSITORY_ID`
- `GITHUB_APP_ID`, `GITHUB_APP_INSTALLATION_ID` and
  `GITHUB_APP_PRIVATE_KEY_PATH` (absolute path to the PEM)

Choose a completed failed same-repository `push` run in a small, non-sensitive
Python repository. Approve the exact workflow bytes at the failed head
commit, then provide their SHA-256. The supported recipe checks out that head,
uses Python 3.12 and pytest 9.2.0, and runs ordinary pytest against `tests/`
with `src/` importable. Keep the job and step names explicit. Use `pytest`
and `Run pytest` for the defaults. Only existing UTF-8 Python files below
`src/` and `tests/` are staged, so the repo must reproduce without project
configuration, plugins, fixtures outside those directories, target dependency
installation or external services. The test profile requires no skipped or
expected-failure outcomes.

For a new test repository, use a small failing assertion in `tests/` whose
fix belongs in a return expression under `src/`. A compatible
`.github/workflows/ci.yml` is:

```yaml
name: CI
on: push
permissions:
  contents: read
jobs:
  pytest:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683
        with:
          ref: ${{ github.sha }}
          persist-credentials: false
      - uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065
        with:
          python-version: "3.12"
      - run: python -m pip install pytest==9.2.0
      - name: Run pytest
        env:
          PYTHONPATH: src
        run: python -m pytest -q -p no:cacheprovider --import-mode=importlib tests
```

Get the repository ID with `gh api repos/OWNER/REPO --jq .id`. Review
the workflow at the run's failed head commit and hash those exact bytes.
From a checkout that has the failed commit:

    git show FAILED_HEAD_SHA:.github/workflows/ci.yml | shasum -a 256

The App settings show the App ID. The installation settings URL ends in
the installation ID. Keep the PEM contents and tokens local.
[Register an App](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/registering-a-github-app)
· [Install on selected repositories](https://docs.github.com/en/apps/using-github-apps/installing-your-own-github-app)
· [Generate a private key](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/managing-private-keys-for-github-apps)

From this checkout:

    rtk uv run self-healing-ci repair-github OWNER/REPO RUN_ID \
        --workflow-sha256 REVIEWED_WORKFLOW_SHA256 \
        --output /path/to/new-report.json

Use `--workflow-path`, `--job-name` or `--step-name` if the approved workflow
uses other names. The default path is `.github/workflows/ci.yml`. The report
contains provenance, validation counts and cleanup status. Source, signed
URLs, secrets, raw logs, prompts and model responses stay out of the report.
The CLI defaults to the installed K2 Q8_0 artifact and b12823 binary. Set
`--llama-server` and `--model-file` if the same pinned assets are in other
locations. The default context is 8,192 tokens. Use `--context-tokens 16384`
when the host has memory headroom, or `--context-tokens 4096` to reduce memory
use. The model process starts only
after matching the failed baseline, stops when the memory guard trips, and is
reaped before the report is written. Exit 0 means verified, exit 1 means
local repair was unverified, and exit 2 means setup or intake was blocked.
GitHub remains read-only.

## Publish a verified repair

`publish-github` uses the same intake and validation flags as `repair-github`
and also requires `--expected-head` with the approved failed commit SHA. The
base is the default branch unless the operator explicitly supplies an
approved `--base-branch`. The selected branch must still be at the failed head.
The command verifies a candidate in the same invocation before requesting a
separate installation token scoped to the allowed repository with **Contents**
and **Pull requests** read and write access. The intake token remains scoped
to Actions and Contents read access.

    rtk uv run self-healing-ci publish-github OWNER/REPO RUN_ID \
        --expected-head FAILED_HEAD_SHA --workflow-sha256 REVIEWED_WORKFLOW_SHA256 \
        --context-tokens 8192 --output /path/to/new-publication-report.json

Add `--save-candidate /private/directory/candidate.json` to retain the exact
verified patch before publication. Use an existing owner-only directory
outside Git. The checkpoint is created with mode `0600` and contains the
patch, its digest, pinned workflow provenance and validation metadata.
`--resume-candidate` with the same path and a new report path re-fetches
the failed run, reapplies the patch and checks it again in OrbStack with
zero model calls.
When publication uses `--allow-function`, replay requires the same explicit
scope and revalidates all changed files.

Successful publication creates one `codex/repair-…` branch and a pull request
for human review. The description records the run, failed commit, observed
test counts, validation image and patch digest. A repeat attempt can recover
an exact existing submission. Conflicting or closed submissions stop the
command. The command rechecks the base before creating the branch and pull
request and records any known partial publication on failure. Exit 0 requires
verified publication. Exit 1 indicates an unverified repair. Exit 2 indicates
an intake, configuration or publication blocker. The agent never merges,
approves or deploys a repair.

## Detect and queue GitHub failures

`watch-github` polls the latest page of failed pushes for one approved
workflow using the read-only App token. Supply the numeric workflow ID and
the reviewed digest. Use a state file in an existing owner-only directory
outside Git.

    rtk uv run self-healing-ci watch-github OWNER/REPO WORKFLOW_ID \
        --workflow-sha256 REVIEWED_WORKFLOW_SHA256 \
        --state-file /private/directory/failures.sqlite --scans 6

Each scan commits new findings before emitting them. The queue deduplicates
by repository ID, run ID and attempt. It also reports up to 100 pending
entries from the saved queue so an interrupted scan can be resumed. A scan
checks up to 20 recent workflow failures. The watcher performs discovery
and queueing. Select a saved run through `repair-github` and pass its
`--expected-attempt` and `--expected-run-head` to check the recorded
attempt and commit during intake.

For an explicitly authorized repair beyond a return expression, give
`repair-github` one or more `--allow-function src/module.py:function_name`
flags. This applies the bounded function-body policy to the named existing
top-level functions across up to three source files. The controller still
reproduces the failure and checks the candidate in OrbStack before reporting
a verified result.

## Run the autonomous demo

The verified live environment uses macOS arm64, OrbStack, Python 3.14.7,
uv 0.13.5, and the local K2-Horizon 7B Q8_0 GGUF. Use llama.cpp build b12823
and the defaults described under manual intake. The runtime checks the exact
model digest and the validator uses the pinned image ID. Compare the image
ID with `VALIDATOR_IMAGE` in the GitHub intake module.

1. Sync the locked dependencies and run the local checks above. Confirm the
   pinned image with `docker image inspect self-healing-ci-validator:m02 --format '{{.Id}}'`.
2. Configure the dedicated App and repository allowlist as described under
   manual intake. Grant Actions read, Contents read and write, and Pull
   requests read and write on only the approved repository. Metadata read
   is implicit.
3. Review the workflow bytes and approve their SHA-256 digest, numeric
   workflow ID, target branch, and repair scope. Push a representative source
   defect to a separate approved demo branch using the reviewed workflow.
4. Run the worker once the push has completed. It discovers the run ID
   from GitHub. Use an existing mode `0700` directory outside Git.

       uv run --locked self-healing-ci auto-github OWNER/REPO WORKFLOW_ID \
           --workflow-sha256 REVIEWED_WORKFLOW_SHA256 --base-branch APPROVED_BRANCH \
           --state-file /private/directory/demo.sqlite \
           --allow-function src/module_a.py:first_function \
           --allow-function src/module_b.py:second_function

5. Compare the PR's exact changes and CI against the private report and
   checkpoint. Run the same worker command with the same state file to check
   duplicate handling. A verified checkpoint also supports manual replay
   without model inference.

```mermaid
flowchart LR
    A["Approved GitHub Actions failure"] --> B["Read-only discovery and SQLite queue"]
    B --> C["Immutable intake and isolated baseline"]
    C --> D["Local K2 and patch policy"]
    D --> E["OrbStack verification"]
    E --> F["Private checkpoint"]
    F --> G["Scoped App publication"]
    G --> H["Reviewable PR"]
```

The worker polls up to 20 recent failed pushes per scan. By default it
processes one job. It rejects agent repair branches, holds an exclusive
lock for its queue and records terminal outcomes. When a job is interrupted,
one restart can revalidate a saved candidate and reconcile publication.
An interrupted job without a checkpoint is blocked to avoid launching
another model while earlier cleanup is uncertain.

The supported verifier is an approved pytest workflow. Project-owned pytest
checks can exercise Python lint and configuration behavior within the
authorized source scope. Standalone Ruff or other linter workflows,
formatting-only changes, dependency installs and lockfile fixes, package
build failures, and edits to workflow or configuration files remain
unsupported. The publisher creates repair branches and PRs for human review.

## V2.2 revisioned engineering

Use `engineer` on an authorized local Git checkout. Authorize canonical
Python source prefixes with `--write-root`. `--allow-create` and
`--allow-delete` enable those file operations separately. The worker
keeps candidate changes in its session and gives each edit or revert a
new revision with a bounded applied diff. Its report contains the trace,
action outcomes, inference timings and final diff.

The first turn receives excerpts selected from failing tests, traceback
locations, symbol references, local imports and available parent-commit
changes. The model can inspect any authorized workspace path and chooses
which repairs and checks to attempt. The prompt keeps the current diff
and remaining failures visible. Repeating verification of the same red
bytes returns the recorded result and requires progress in the same batch.

    uv run --locked self-healing-ci engineer /path/to/checkout \
        --write-root src/ --max-changed 12 --allow-create \
        --oracle /private/directory/oracle.json \
        --output /private/directory/workspace-report.json

The optional private oracle file contains a Python `program` that prints a
single JSON observation and an `expected` JSON value for independent
comparison. Place it and each fresh report in an existing owner-only
directory outside Git. Protected pytest runs and the independent check
both use the pinned OrbStack validator. The model sees public test
evidence, and the independent check stays outside its context.
Set the session limits with `--turns`, `--seconds`, `--actions` and
`--executions`. The deadline reserves up to 112 seconds per final
sandbox check, including Docker control time, and 15 seconds for session
cleanup. Baseline reproduction and inference also need time within
the session limit. The historical K2 profile uses 4K context and defaults
to mapped CPU weights. An operator can select Metal layers using
`--gpu-layers` on the local runner. The owned server reuses a matching prompt prefix
inside its single authenticated session. Prompt cache persistence and
context checkpoints stay disabled. The existing memory guard still applies.

The local `engineer` command also accepts `--model gpt-oss-20b-mxfp4`.
Supply a local GGUF with `--model-file` or place it in the project model
cache under `gpt-oss-20b/gpt-oss-20b-MXFP4.gguf`. The runner checks the
artifact against [the pinned ggml-org revision](https://huggingface.co/ggml-org/gpt-oss-20b-GGUF/tree/41e8a94d15d62070b36cf4553a0250717ecf46b8).
Set GPT-OSS context with `--context-tokens` (4096 or 8192) and Harmony
effort with `--reasoning-effort` (`low`, `medium`, or `high`).
The recovery profile uses `--context-tokens 8192 --reasoning-effort medium
--gpu-layers 12 --kv-cache host`. It completed a guarded Harmony smoke
test. The same typed actions and verifier gates apply to both models.

Use `--direct-diagnostic` with GPT-OSS at 8K and an approved private
oracle to assess repair reasoning on a small Python snapshot. The model
proposes one authorized edit and can revise it once after red protected
tests. The controller owns both verification gates. The report labels
this mode as a diagnostic.

The existing GitHub commands accept the same workspace scope and budget.
Use `--workspace-oracle` for GitHub publication and the autonomous worker.
A durable queue binds its workspace and oracle to the approved profile.
The checkpoint stores the verified file delta, and replay requires fresh
protected and independent validation before creating a reviewable PR.

## V2.1 investigative repair

Use an authorized local Git checkout containing canonical Python files
under `src/` and `tests/`. Give the runner a fresh report in an existing
owner-only directory outside Git.

    uv run --locked self-healing-ci investigate /path/to/checkout \
        --output /private/directory/investigation.json --native-probe

The model chooses searches, reads, import and symbol lookups, history,
parent diffs, failure evidence, and isolated pytest diagnostics. It chooses
when to propose a patch or stop. The report records its stated reasoning,
selected actions, returned evidence, and independent validation outcomes.
Use `--actions`, `--seconds` and `--diagnostics` to set hard limits.
`--fixed-context` runs the earlier strategy on the same local verifier.
The native probe enables structured dispatch when the server returns an
acceptable tool call. Typed actions use the same validation and execution
path and serve as the fallback.

Add `--investigate` to `repair-github`, `publish-github` or `auto-github`
to use model-directed retrieval within the existing GitHub authorization
and publication gates. An autonomous queue binds the selected strategy and
budgets to its profile. Use a fresh state file to switch strategies.

## M02 evidence and limits

Historical Gemma evidence records two complementary results from the earlier
milestone. The primary DeepSeek acceptance report is recorded in [PLAN.md](PLAN.md).
DeepSeek passed both original frozen cases in one run. The adviser approved
progression to M03 with a documented limitation: the separate rounding probe
did not reach the failed-candidate-to-model-revision cycle. M03 later
demonstrated that cycle on the authorized private GitHub demo. M05
demonstrated a separate two-file repair within the same bounded verifier.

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
kernel escape. Webhooks and deduplication, branch publishing, pull requests,
merges, deployments, and approvals remain deferred.
