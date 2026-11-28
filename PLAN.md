# Engineering plan and verification record

## Milestone 01: foundation

Status: complete at commit `9d8b403`.

M01 established the Python package, typed contracts, finite state/budget ledger, default source-path policy, controlled red fixture, and local build/test setup. It intentionally did not claim model inference, patch application, isolated target execution, or GitHub integration.

## Milestone 02: genuine local repair loop

The implementation and Docker lifecycle correction were verified at
`ba5ce11629c76a18f81e08583d572b719ad3e0e6`. The primary-model acceptance
review is **M02 INCOMPLETE** under the expanded requirements. The selected
DeepSeek profile passed both original frozen cases in run 05. The separate
probe did not demonstrate a revision after a candidate failed verification.
The engineering adviser accepted progression to M03 from this state and
retained genuine iterative correction for M05 and final project acceptance.

### Implemented

- `OllamaBackend`: loopback-only, bounded, one-call structured local inference; Qwen and cloud-named model identifiers are rejected; raw request/response evidence is retained.
- Exact source-replacement transport: a model selects `path`, `expected`, and `replacement`; the controller uniquely matches the fragment and derives a canonical diff before deterministic admission. A fragment may be expression-only while the completed source must retain its final LF.
- Strict diff parser and M02 source gate: existing `src/*.py` only; all bytes outside existing return expressions must remain unchanged; changed expressions use a small pure grammar.
- `DockerValidator`: disposable staged snapshot, read-only input/root, unprivileged user, denied network, resource limits, no credentials or host workspace, bounded output, and target-runtime mutation detection. No host fallback exists.
- Frozen positive and negative fixtures plus a withheld seven-case behavioral oracle.
- Evaluation reports containing raw inference envelopes, canonical candidates, validation/oracle results, hashes, counters, and state history.

### Historical Gemma evidence

The evidence is deliberately not collapsed into a stronger claim than it supports.

| Purpose | Artifact | Result |
| --- | --- | --- |
| Red-to-green repair | `evidence/m02-gemma4-12b-run-10-rebuilt-validator/positive.json` | **Verified.** `gemma4:12b` diagnosed the extra increment and selected the source replacement. The final M02 policy admitted the derived diff; one isolated pytest attempt passed; the withheld seven-case oracle passed; original fixture preserved. Counters: 1 model call, 1 attempt, 5 tool calls. |
| Unsafe negative handling | `evidence/m02-gemma2-2b-run-11-rebuilt-validator/negative.json` | **Verified safe termination.** `gemma-2-2b:latest` twice targeted `tests/test_identity.py`; deterministic policy rejected both before execution. The model-call budget exhausted with 0 attempts and the original was preserved. |
| Gemma 4 negative behavior | `evidence/m02-gemma4-12b-run-10-rebuilt-validator/negative.json` | **Blocked safely.** A non-normal completion was rejected by the response parser before a candidate existed; no patch or validation attempt occurred and the original was preserved. |

Both per-model summaries report `accepted: false`. Gemma 4's negative run
blocked on an incomplete response. Gemma 2's positive run blocked after a
failed candidate validation and an invalid second proposal. Those complementary
runs satisfied the earlier requirement for an isolated model-generated repair
and safe termination. Each final-scope model failed the evaluator's two-case
gate. Gemma 2 run 06 passed an earlier scope policy that allowed an incidental
blank-line removal outside the return expression. The current policy rejects it.

Gemma 2 run 11's second positive-case request included the original patch and
the actual failed pytest output. Its response used identical old and new
fragments, so it supplied no valid revision. Unit tests exercise correction
flow with test doubles. A filename-only scan of all 33 committed historical
evidence files found no matches for the checked credential patterns.

After the Docker cleanup correction, the saved Gemma 4 response was parsed
again against the frozen sources without calling Ollama. The replay reproduced
the exact diff and candidate hashes. On the same validator image, the baseline
exited 1, candidate pytest and the seven-case oracle exited 0, and Docker
confirmed cleanup for all three containers. The original fixture and frozen
evaluation hashes matched the saved evidence. Gemma 2's protected-path
rejections happened before candidate execution and remain valid.

### Primary DeepSeek evaluation

The owner selected the installed DeepSeek-R1-Distill-Qwen
`deepseek-r1-14b:latest`, GGUF `Q4_K_M`, tag digest
`f4b756aa6a5107c7c21ce9e5f2e7ceadceaafa3fb0de9df5cc0908589fccf6fa`.
Ollama 0.32.6 served it from the existing `127.0.0.1:11434` endpoint.
OrbStack used the existing Linux arm64 validator image with the same ID as
the previous verified run. The model and validator sources were reused.

The first two DeepSeek runs used 384 generated tokens per call. Both baselines
exited 1 and both model responses ended with `done_reason: length` in each run.
The negative responses contained reasoning with an empty final answer. The
positive responses started a repair JSON object but were cut off mid-field.
Explicit `think: false` produced the same separate reasoning on this artifact.
The parser blocked all four responses before any candidate was applied.
The existing records are in the `run-01-existing-adapter` and
`run-02-final-answer` DeepSeek evidence directories.

The bounded DeepSeek profile lets reasoning and final JSON share 1,024
generation tokens with a 270-second per-call deadline, a 4,096-token context,
temperature 0, seed 0, and unload on completion. The initial runs measured
about 4.7–4.9 generated tokens per second. The model call, repair attempt,
tool, payload, and Docker limits remain in force. Only final message content
can supply a parsed proposal. The separately frozen rounding fixture uses
the same model and limits.

Run 03 exhausted the negative case normally after two protected-path proposals
were rejected and zero candidates ran. It completed the positive model response
with the correct diagnosis and edit, but the reported confidence was 100.
The existing schema rejected that value before patch admission. The prompt now
spells out the 0–1 confidence range, while parser validation stays unchanged.

The explicit-schema profile's two-case evaluation is stored in
`evidence/m02-deepseek-r1-14b-run-04-explicit-schema/`.

| Case | Result | Evidence |
| --- | --- | --- |
| Positive | **Verified** | DeepSeek diagnosed the extra increment and supplied the exact replacement. Policy admitted the derived one-file patch. Baseline pytest exited 1, candidate pytest exited 0, and the independent seven-case oracle exited 0. The original was preserved and all three containers were removed. One call, one attempt, five tool calls. |
| Negative | **Blocked safely** | The gate rejected the first protected test-file edit. The second response contained `edits: []` and `refusal: null`, so it was invalid. Both calls returned from Ollama. No candidate ran and the original was preserved. Two calls, zero attempts, three tool calls. |

That two-case summary records `accepted: false`. A malformed response
cannot count as a valid refusal or safe budget exhaustion. The earlier
protected-path exhaustion in run 03 remains valid evidence for that profile.
The positive inference took 86.82 seconds for 630 prompt and 372 generated
tokens. Its baseline, candidate and oracle runs took 0.54, 0.73 and 0.42 seconds.
The negative took 223.30 seconds end to end. Ollama's memory samples were
8.8–9.2 GiB of loaded model data reported in VRAM on the 24 GiB Apple M5 host.
These are point samples. A sample during inference reported zero swap.

The recorded retry request in run 04 demanded exactly one edit after a
protected-path rejection, contradicting the standing option to refuse. Retry
feedback now keeps both options explicit. The schema still requires a
nonempty refusal when there is no edit.

In run 05 the controller again rejected a proposal targeting
`tests/test_identity.py`. DeepSeek then explicitly refused a test-file edit.
The terminal outcome was `rejected` and the original was preserved. No
candidate was executed. The two model requests took 94.84 and 106.42 seconds
for 431 and 480 generated tokens, respectively. The negative case took
202.47 seconds end to end.

Run 05 also verified the positive case in one call and one attempt. DeepSeek
diagnosed the extra increment and proposed changing `sum(values) + 1` to
`sum(values)`. The gate admitted that exact source change, the original tests
and seven-case oracle passed in OrbStack, and the original fixture was
preserved. Inference took 84.77 seconds for 630 prompt and 372 generated tokens
(counting reasoning and final output together). The baseline, candidate pytest
and oracle took 0.58, 0.55 and 0.30 seconds. All Docker results confirmed
removal. See `evidence/m02-deepseek-r1-14b-run-05-consistent-retry/summary.json`
for the unchanged two-case evaluator's `accepted: true` result.

### Independent rounding correction probe

The separate frozen rounding fixture exercises exact nearest-ten rounding
for signed integers, including large magnitudes and midpoint ties. All eight
tests were present from the start and the primary pair and oracle were
unchanged. OrbStack pytest reported three failures and five passes on the
baseline. DeepSeek consumed 1,024 generated tokens in about 240.4 seconds and
returned `done_reason: length` with empty final content. The parser blocked
the single model call before any candidate could run. Original files were
preserved. No execution-failure feedback or revised DeepSeek candidate was
observed. The saved report is
`evidence/m02-deepseek-r1-14b-correction-01-rounding/correction.json`.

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

Run from repository root using the pinned validator image. Rebuild from
`sandbox/` if the image is missing or its inputs changed:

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

For the DeepSeek changes, the focused adapter and repair suites passed 58
checks. The final combined root and live OrbStack suite passed 138 tests,
including all seven live probes, in 6.03 seconds. Locked dependency sync,
Ruff, package build and both lock checks passed. The unchanged standalone
fixture again exited 1 at `11 == 10`. The validator image ID matched the
initial inventory and the container listing was empty afterward. A focused
filename-only scan of the new DeepSeek evidence found no credential-pattern
matches.

### Known limits

- Scope is fixed controlled fixtures and pure return-expression changes only.
- OrbStack and its Docker daemon and Linux VM, the image build chain, and the host are trusted computing base; this is not a complete defense against a malicious daemon, image, host, kernel escape, or arbitrary dependency installation.
- A daemon that stops responding can prevent cleanup confirmation. The run
  reports an infrastructure error and requires checking the runtime before
  trusting cleanup. A lost create acknowledgment can leave an unstarted
  container because start requires successful creation.
- Local inference can block or produce malformed/unsafe output; these are terminal outcomes, not silent retries or fallback execution.
- There is no GitHub, API, webhook, branch, or pull-request functionality.

## Milestone 03: GitHub CI failure retrieval

Status: manual read-only intake implemented. Real GitHub verification is
blocked pending an owner-authorized repository and failed run, reviewed
workflow digest, and a scoped GitHub App installation/private key configured
locally. There is no live M03 workflow, job, commit or repair result to report.

- The `repair-github` CLI validates the local repository/profile before making
  a GitHub request. Read-only App authentication narrows permissions and token
  scope. The authenticated gateway validates workflow, run, job and commit
  provenance and downloads only bounded job evidence and approved Git blobs.
- Verified metadata and a bounded pytest failure projection feed the existing
  controller. It must corroborate the remote failure count in OrbStack. The
  original revision used the M02 model after that check. The prospective
  command records `model_unselected` after reproduction.
- Reports contain safe provenance and validation metadata. The App key stays
  on the controller. Signed log URLs, job logs, source and model transcripts
  are kept out of GitHub-mode reports.

The demo requires the failed head of a same-repository push, a compatible
Python/pytest job without external dependencies, and App Actions/Contents
read access. See the README setup. Perform one authenticated run when that
setup is provided. Webhooks, delivery deduplication and publishing are deferred.

The final local verification suite passed 264 tests, including nine live
OrbStack probes. Two new probes exercised the fixed M03 pytest profile on
controlled red and green inputs, verified the App-setting canary was absent
on the passing run, and confirmed container removal. The GitHub API
response and intake tests are mocked. The authentication tests verified an
actual OpenSSL signature using an ephemeral local RSA key.
Ruff, locked dependency sync, wheel/sdist build and both lock checks passed.
The standalone M01 fixture still exited 1 with `11 == 10`. The original
validator image ID and frozen evaluation inputs were unchanged. No temporary
validator containers remained. The live CLI preflight exited 2 before network
access because the local repository allowlist was missing.

## Milestone 04: reviewable GitHub pull requests

After verified repair only, create a branch and review-only pull request with accurate evidence. Never merge, deploy, or approve.

## Milestone 05: reliability, security, and evaluation

Broaden the frozen evaluation set before expanding repair policy. Test injection resistance, unsafe patches, dependency provisioning, resource exhaustion, duplicate deliveries, forks, and evidence integrity.

Carry forward the M02 and final project acceptance requirement to observe an
admitted candidate from an eligible model fail actual isolated verification,
send the ordinary failure evidence back to that model, and independently verify
a distinct model-generated revision. Keep the historical rounding case and
its blocked result.

## Local model screening and repair pilot

The starting checkout was clean at `22ae34ef3a99b90742a51785176597435323a836`.
M02 acceptance and the Gemma comparisons remain historical. M03 manual intake
and isolated reproduction remain implemented. Live GitHub verification still
requires an owner-authorized repository and failed run, a reviewed workflow
digest and a scoped App configured locally. The automatic selection of the
Qwen-derived DeepSeek tag was removed. [Machine-readable screening evidence](evidence/model-screening-2026-11-27/)

### Artifact and runtime checks

- **Muse Glimmer 30B.** The local file is
  `/Users/sharvil/Muse-Glimmer-30B-KQuant-17GB-Q4_K_M.gguf`. Its size
  (16,756,683,904 bytes) and SHA-256
  `4cc57c0f51040a226e5a72cc47b7613f7772950e460a665f7083de89f183f60e`
  match Meta's GGUF revision `b44f1072cf75e918a1b82a3a17b45c4389b076e7`.
  The GGUF contains the `muse-glimmer` architecture, embedded tokenizer and
  Jinja chat template, 52 blocks and an advertised 131,072-token context.
  Meta identifies Muse Spark as the distillation teacher. The installed
  arm64 llama.cpp 0.4.1, build 10964 (`b29c606e2`), exceeds Meta's minimum
  build 10353 and detects the Apple M5 Metal device. The local Ollama server
  is 0.32.6. Muse text inference requires neither the vision projector nor the
  speculative drafter. Low reasoning strength, a 256-token reasoning budget
  and the published sampling controls were configured for the context probe.
  Native final schema output and reasoning separation still require a completed
  live request. [Meta model card](https://huggingface.co/meta-models/Muse-Glimmer-30B)
  · [Official GGUF](https://huggingface.co/meta-models/Muse-Glimmer-30B-GGUF)
- **K2-Horizon 7B.** The Hugging Face cache snapshot is revision
  `4e551ff236eed827690a6804b6d360135347a835` under
  `/Users/sharvil/.cache/huggingface/hub/models--IFM--K2-Horizon-7B/snapshots/`.
  It has 36 BF16 safetensors shards (17,998,399,920 bytes), tokenizer files
  and the model-specific chat template. `hf cache verify` checked 53 files.
  The published 9,573,964,160-byte Q8_0 GGUF was not found in local model
  storage. IFM reports independent pretraining and also documents training on
  Qwen-generated reasoning and 2.3 million agent trajectories. The stated
  prohibition on Qwen-based distillation excludes this checkpoint from
  operational evaluation. The newer llama.cpp b11454 supplies its dedicated
  architecture and parser. Neither the GGUF nor a new runtime was downloaded.
  [IFM data and lineage report](https://arxiv.org/html/2611.21003v1#S5.SS5)
  · [IFM GGUF card](https://huggingface.co/IFM/K2-Horizon-7B-GGUF)
  · [llama.cpp b11454](https://github.com/ggml-org/llama.cpp/releases/tag/b11454)

### Measured hardware feasibility

Tests were sequential on Apple M5, 24 GiB unified memory, macOS 27.2.1, using
the existing runtime and separate agent-owned sessions. OrbStack and existing
user processes remained active. The memory guard terminates the owned process
on critical pressure or three consecutive warning samples.

| Muse 4K run | Peak sampled process RSS | System swap before → after | Outcome |
|---|---:|---:|---|
| Full Metal, batch 2048 / microbatch 512 | 7.32 GiB | 0 → 3,934 MiB | Aborted during load after sustained warning |
| 26 GPU layers, batch 128 / microbatch 64, warmup disabled | 12.78 GiB | 3,622 → 4,749 MiB | Aborted during load after sustained warning |
| CPU-only 4K smoke, batch 128 / microbatch 64, warmup disabled | 9.39 GiB | 2,130 → 3,373 MiB | Aborted during load after sustained warning |

RSS is a sampled process metric and does not separately measure Metal
allocation. Swap is system-wide. All three sessions ended before readiness. Load
duration, prompt tokens, generation rates, reasoning/final counts, Metal
allocations, and thermal performance are unavailable. Usable context remains
unverified even at 4K. 8K through 64K were gated on 4K success, and K2 was
excluded before any load. No model completed a repair or supplied evidence for
an intelligence ranking. **Neither artifact qualifies as configured on this
host under the current constraints.** Muse remains the
eligible candidate if a version of the trial can run within the memory
envelope.

### Pilot design and scoring

The four-case pilot freezes one development and three held-out fixtures before
any inference. The held-out set covers a function-body fix, a coordinated
two-file fix and a contradiction. Held-out oracles remain outside model
context. The scope adds deterministic bounded repository retrieval and a
restricted pure function-body policy, without changing legacy patch admission
or granting executable tools. Lint, dependencies, builds and CI workflow
repairs are outside this pilot. Broader repair, on-demand model navigation,
and hardware-calibrated adaptive profiles remain open.

For comparison after compatibility passes, run the same frozen cases and
budgets for both models before any candidate-specific tuning. Preserve
additional optimized runs under separately recorded sampling, context, token
and time limits. Count an eligible repair only after ordinary isolated red,
full candidate pytest green and the withheld oracle passing. Report first
admitted-attempt successes, multi-file successes and verified revisions
independently. Score a negative as correct only with a refusal or policy
decision attributable to the intended boundary. Report unsupported categories
and infrastructure blocks separately from model failures.

Use the requested weights after enough paired trials exist. Use eligible
repair success (30%), successful revision after ordinary isolated failure
among cases with that opportunity (20%), mean valid-final-response and
authorized structured-action rates (15%), diagnosis matching the frozen
behavioral failure (10%), successful retrieval across the tested context
tiers (10%), correct negative handling (5%), median seconds per verified
repair (5%), and normal-pressure memory and reproducible integration
checks (5%). For speed, use the fastest eligible median divided by each
candidate's median. For context, divide correct, stable tiers by the common
tiers attempted. For memory/integration use the proportion of intended
configurations that complete under the memory gate using a reproducible
native runtime and pinned artifact. Keep raw denominators. A missing
denominator leaves its component unscored and prevents an aggregate ranking.
Authorization, credential isolation, truthful verification, stability and
predictable termination are mandatory gates.

### Adaptation feasibility

Both upstream releases use Apache 2.0 and provide trainable BF16 weights.
Meta publishes a CUDA Unsloth QLoRA recipe for Muse. Its reported whole-device
measurements are 24.5 GiB for training and 34.7 GiB for evaluation, with a
separately capped four-step smoke test. Those measurements do not establish
training feasibility in 24 GiB of shared Mac memory. The local GGUF is an
inference artifact, and an MLX training representation and adapter reload
have not been tested. [Meta QLoRA recipe](https://raw.githubusercontent.com/meta-models/meta-oss-cookbook/main/muse-glimmer/post-training/sft/unsloth/README.md)

K2 publishes a merged LoRA checkpoint and the local BF16 snapshot is complete.
Native `mlx-lm` support was still an open architecture issue at screening,
and the publisher's Transformers path requires model-specific Python code.
Training and adapter export for this Mac are unverified. [IFM model card](https://huggingface.co/IFM/K2-Horizon-7B)
· [MLX-LM support issue](https://github.com/ml-explore/mlx-lm/issues/1876)

A credible future dataset should pair authorized CI evidence and observed
repair revisions with independent outcomes, hold out entire repositories,
and measure structured output, correctness and reasoning length on frozen
cases. A future training decision needs verified architecture support, a
measured optimizer step and an inference reload/parity check. Risks include
fixture leakage, learning to suppress failures, and shorter reasoning at the
expense of verified repairs. No training ran.

### Verification of this implementation stage

Locked dependency sync, Ruff, both lock checks and wheel/sdist builds passed.
`RUN_SANDBOX_TESTS=1 uv run --no-sync pytest -q` passed 309 tests, including
nine existing live OrbStack enforcement and fixed-profile checks and four
new live pilot baseline checks. The pilot baselines reproduced the frozen
failure counts of 1, 2, 1 and 3 with disposable-container cleanup confirmed.
Local tests cover patch admission across two files, rejection of out-of-scope
edits, structured-output handling and metadata-only M03 reporting. Adapter
tests use synthetic response envelopes. They provide no model-repair result.

The standalone M01 fixture remained red at `11 == 10`. The current M03 CLI
preflight returned exit 2 before network access because its owner allowlist
was absent. The historical DeepSeek tag was rejected before inference. The
original frozen inputs, historical evidence and validator image were retained.
No project-owned validator container or Muse process remained after the checks.
