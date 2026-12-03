# Engineering plan and verification record

## Version 2.2: revisioned engineering workspace

This increment starts from `de0f9320e6addd0b6a8abb2305f3597e6d6dbbd3`.
The V2.1 recorded replay remains verified evidence of a correct model edit.
Its live trajectory remains blocked.

The new controller applies model-selected edit transactions against the
current revision. It supports replacement, creation, deletion, revert,
diff, selected-test execution and full verification. Scope is explicit
Python source prefixes and budgets. Protected files stay byte-identical.
The worker keeps current excerpts and labels failed verification by
revision. The typed protocol admits at most four actions per turn.

The App publisher and private checkpoint use exact changed-file inventory
and bytes. Addition and deletion readback includes directory changes.
Publishing requires the existing immutable failure and fresh-base checks,
complete protected pytest results, and the separately approved independent
oracle. The durable worker binds policy and oracle to its state profile.
Publication and replay were exercised by tests with fake remotes.

The acceptance fixture contains a fresh multi-module shipping failure.
OrbStack reproduced two failed and six passing protected tests. The private
oracle checks 24 behavioral cases. It executes separately and compares
observed values against an owner-held result beyond model-visible tests.
No reference repair or faulty function names were supplied to the model.

The first two 4K Metal attempts ended at the existing memory-pressure
guard, at 132.6 and 17.6 local seconds. The second used smaller physical
batches and shorter thinking. The workspace profile disables persistent
prompt caching and context checkpoints and uses memory-mapped CPU weights.
The model artifact and context stay pinned, and the same pressure monitor
continues to stop the owned runtime.

The mapped-CPU run completed six model turns and reached the 900-second
wall deadline during the seventh. It recorded 443 normal pressure samples,
with zero warnings and zero critical samples. K2 used ten actions to
follow the request through the public API, planning, rendering, route
selection and decoding. It identified the forced default lane and the
dropped decoded value. One decoder edit committed as revision 1. The
next replacement targeted a fragment that no longer existed. The worker
executed only the original failing baseline, so the candidate received
neither protected full verification nor an independent result.

**Live acceptance remains unmet.** Mapped CPU loading removed the observed
memory-pressure interruption for this run. Inference latency and repeated
work limited progress within the bounded window. All three traces and the
private oracle remain outside Git. The original checkout stayed unchanged.
The regression matrix passed 528 tests including live OrbStack enforcement.
Ruff, the locked dependency sync and both package builds passed.

### V2.2 stabilization

The controller retains unaffected observations across revisions and reports
the applied diff in the next prompt. It rejects attempts to reapply an
identical edit against unchanged post-edit bytes. Inference and diagnostics
reserve 224 seconds for protected pytest and the independent oracle when
both are configured. The session also reserves 15 seconds for cleanup.

One fresh session started from the same frozen defective revision with the
same protected tests, 24-case private oracle, 4K K2 artifact and
llama.cpp b12823. The local runner requested 16 Metal layers and retained
host KV storage and the existing pressure guard. All 323 guard samples
were normal. Sampled swap usage went from 948 to 940 MiB and owned server
RSS peaked at 7,970 MiB. The runner reaped its inference process.

Five turns completed and the sixth reached the inference cutoff at
660 seconds. The completed responses spent 430.0 seconds processing
5,680 prompt tokens and 202.4 seconds generating 745 tokens. The trace
recorded nine useful actions, two redundant actions and zero rejections.
The model traced the failure across modules, made one source edit at
revision 1 and selected full protected verification. Two tests still
failed and six passed. It requested verification again on the same
revision without editing the decoding path. The controller reused the
red result. The independent gate remained pending.

**Live acceptance remains unmet.** Prompt processing dominated the time
budget and the model also failed to revise after red test evidence. The
frozen checkout and oracle were preserved. The trace, memory samples and
controller manifest remain private. This was the only new inference trial.
The unseen case and V2.3 are deferred until the acceptance gate passes.

The focused suite passed 97 workspace, runtime and GitHub regression
tests and four live OrbStack checks. Ruff and the diff check also passed.

### V2.2 intelligence efficiency decision gate

Workspace sessions now start with a bounded evidence packet selected
from observed pytest failures, file locations, symbols, imports and
available parent-commit changes. The owned K2 server reuses the matching
prompt prefix within its one authenticated slot. Idle-slot caching,
context checkpoints, slot endpoints and context shifting stay disabled.
A repeated verification of identical red bytes returns the recorded
result. A redundant batch then ends the session.

The one frozen trial used the same 4K artifact and 16-layer Metal
profile with a 1,800-second bound. Initial evidence included the failing
tests, public entry point, decoder and planner. Across seven completed
turns the runtime reused 6,021 of 10,329 input tokens, leaving 4,308
tokens to process in 288.2 seconds. Generation took 222.8 seconds.
All 260 guard samples were normal, sampled swap held at 940 MiB, and
owned server RSS peaked at 7,979 MiB. The runtime was reaped.

The model again edited lane selection only. The original and candidate
both had two failed and six passed protected tests. The model requested
verification of the same red bytes, ending the session after 530.4
seconds with time still available. Seven actions were useful and seven
were redundant. The 24-case oracle remained pending. The original
checkout, oracle and historical evidence were preserved.

**The V2.2 acceptance gate remains open.** Prompt reuse reduced
processing, and generation remained slow. The decisive failure was
the model's omission of decoding and its failure to act on the new
test evidence. Keep K2 as the local reference and supplement it with a
stronger coding reasoner before considering a replacement for the
pinned runtime. This ends the K2 tuning cycle. The unseen case and V2.3
remain gated. The focused suite passed 105 tests. A temporary Git
fixture verified snapshot-scoped parent change detection.

### V2.2 GPT-OSS model replacement evaluation

The workspace dispatch interface now accepts a model backend without
choosing its prompt format or generation budget. GPT-OSS uses the pinned
llama.cpp b12823 build, the embedded Harmony template, configurable
reasoning effort and final-channel JSON. The K2 adapter retains its
historical settings. Four focused tests cover final-channel dispatch,
Harmony delimiter escaping, checksum enforcement and memory cancellation.
The targeted suite passed 79 tests.

The ggml-org GPT-OSS-20B MXFP4 GGUF was fetched at revision
`41e8a94d15d62070b36cf4553a0250717ecf46b8`. The local file matched the
upstream length of 12,109,566,624 bytes and published SHA-256
`27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901`.
The intended profile was 8K context, medium effort and 24 Metal layers,
within the existing execution and cleanup reserves.

**Initial attempt blocked before inference.** OrbStack timed out during
frozen baseline reproduction, so the lazy model server never started.
Docker information, version, pinned-image inspection and container-list
requests also reached their control deadlines. OrbStack reported running
and its Docker socket returned zero bytes to a direct ping.

**Resumed attempt blocked by host memory pressure.** OrbStack responded
and the pinned image reproduced two failed and six passed protected
tests with cleanup confirmed. The frozen checkout and oracle hashes
matched the prior evidence. The same GPT-OSS profile reached its first
inference request. After three consecutive warning samples, the
watchdog stopped the server and the transport closed. Swap usage rose
from 876 to 1,593 MiB and the owned server was reaped. The session
ended after 24.5 seconds with zero completed responses, zero actions
and candidate revision zero. Host pressure returned to normal after
cleanup.

Both GPT-OSS outcomes are infrastructure failures. The historical K2
result remains a completed model attempt whose candidate failed
protected verification. GPT-OSS repair correctness and generation
latency remain unmeasured. The private reports and frozen inputs were
preserved. Model selection, unseen acceptance and V2.3 remain gated.

### GPT-OSS runtime recovery and repository CI

The recovery profile halves the requested Metal layers from 24 to 12
and keeps the KV cache on the host. It retains 8K context, medium
Harmony effort and the 4,096-token completion allowance. GPT-OSS
context, layer offload and cache placement are configurable. The
memory watchdog retains its existing thresholds.

The guarded smoke test completed one Harmony action response on the
pinned artifact and runtime. The 102-token prompt processed at 10.9
tokens per second, and 116 generated tokens completed at 11.9 tokens
per second. The response took 19.1 seconds. All 13 watchdog samples
were normal, swap held at 1,497 MiB, and the owned server was reaped.
The smoke test exercises the inference path. The protected pytest and
private oracle gates still govern autonomous repair acceptance.

Repository CI now runs locked sync, pytest, Ruff and package builds with
read-only repository permissions and commit-pinned actions. Live Docker
enforcement and model evaluation remain separate opt-in checks.

The frozen trial with the recovery profile reproduced two failed and
six passing protected tests using the pinned validator. Seven model
responses completed. Two violated the action or note bounds. The
five accepted batches dispatched eight exploration actions, three of
which were redundant. The eighth request reached its 300-second
deadline, ending the session after 1,110.3 seconds at revision zero.
Protected candidate verification and the oracle remained pending.
The five accepted batches averaged 25.0 prompt tokens and 11.1 generated
tokens per second, with zero cached prompt tokens reported.

All 546 watchdog samples were normal. Swap held at 1,497 MiB, peak
sampled server RSS was 11,217 MiB, and the owned runtime was reaped.
The frozen checkout and oracle matched their original hashes. The
remaining blocker was an inference deadline after exploration without
an edit. The unseen case and V2.3 remain gated.

The first [hosted CI run](https://github.com/Sharvil9/02-self-healing-cicd-agent/actions/runs/46934681270)
passed locked sync, Ruff, pytest with 526 passing and 13 skipped, and
wheel and source distribution builds.

### Direct repair intelligence diagnostic

The recovery trace's two rejected responses shared a combined note and
action-count error. The trace omitted their response bodies and usage.
Accepted replies requested oversized reads that the controller silently
shortened. The action schema, guide and parser now declare consistent
read and note bounds. The controller validates the complete batch
before dispatch and records numeric telemetry for rejected responses.
The pinned API provides aggregate generation and cache counts. It
omits a separate reasoning-token count.

At 11.1 generated tokens per second, the previous 4,096-token allowance
could take about 369 seconds before prompt processing. The GPT-OSS
adapter now allows up to 2,304 generated tokens, with a 1,400-token
reasoning budget and a 360-second request ceiling. The 8K context,
12 Metal layers, host KV placement and watchdog thresholds were kept.

The separate direct diagnostic supplied 4,934 bytes of bounded evidence
from all nine frozen Python files and reproduced pytest failures. Its
controller accepts a single authorized edit, runs protected tests and
permits one revision using red protected-test evidence. The independent
oracle runs after green protected tests and stays outside model context.
This mode records diagnostic evidence separately from autonomous repair.

OrbStack reproduced the frozen baseline of two failed and six passed,
with cleanup confirmed. The first inference request was interrupted
by three consecutive host memory warnings. The session ended after
41.5 seconds and the runtime was reaped. Sampled swap held at 1,465
MiB, and the original checkout and oracle hashes matched. The model returned zero responses,
so there was no candidate or independent result. The direct diagnostic
was blocked by infrastructure, leaving repair intelligence unmeasured
and the autonomous acceptance gate open.

## Version 2.1: model-directed investigation

The `v1-prototype` tag preserves the accepted integrated prototype at
`700c34b9d699ab1d7cc0bb35dc4921beeb1a84fa`. V1 preselects evidence and
limits model repair calls. The investigative mode gives K2 the next evidence
decision and preserves independent policy, isolation, and publication checks.
Existing fixed-context commands and verified checkpoints remain available.

The local runner compares strategies on a frozen Git checkout and stores
complete tool evidence in a private report. GitHub repair, publication, and
the durable worker can opt into the new strategy without changing their
authorization profiles or metadata-only reports.

The native probe returned a dispatchable call on llama.cpp b12823. In a
multi-turn run the model selected tree and CI tools, then emitted multiple
calls in one response. The controller rejected that turn. Typed dispatch
uses per-action schemas and the same authorization checks. Observed
repeated reads led to retaining distinct observations across context rolls.
Wrong proposals returned genuine isolated execution feedback, which can
trigger bounded medium-effort investigation and prevents resubmitting an
identical patch.

The frozen local acceptance checkout has 11 Python files and traces a quote
through account routing, fee policy, credit normalization and settlement.
The initial prompt supplied neither the affected function nor the repair.
OrbStack reproduced two failing tests and five passing tests. The source
checkout remained unchanged through all runs.

| Strategy at 4K | Actual behavior | Controller elapsed |
| --- | --- | ---: |
| Model-directed | 11 K2 requests. The model read CI evidence and seven source or test files. The first patch ran and stayed red. After that feedback the model diagnosed the credit sign and supplied the right edit alongside an undo of the discarded patch. The memory guard ended the session before verification. | 222.9 s |
| Fixed context | Two K2 requests. The first proposal supplied the same sign change. The return-expression policy rejected an existing local name. The second draft contained invalid Python. | 134.6 s |
| Recorded action replay | Zero K2 requests. The controller omitted only the exact inverse whose restored text already existed. After the local-name admission fix, the unchanged model-authored sign change passed all seven tests in OrbStack. | Under 2 s |

The return-expression fix preserves preexisting operands that are read from
an earlier simple assignment in the same function. New names and global or
nonlocal declarations remain outside that extension. An initial 8K attempt
also reached the host memory guard. Observed K2 RSS was approximately
9.3–10.2 GiB on the 4K runs. The runtime was reaped after interruption.
The reports retain native and typed actions, returned evidence, model notes,
the execution failure, and exact candidate replay outside the public tree.

Cross-module retrieval and execution-informed diagnosis were demonstrated.
An uninterrupted model-directed green run remains unverified. The fixed
path was faster on this small case and generated the same repair. The next
evaluation should exercise a fresh case under the updated revision-base
contract and measure whether compact evidence reduces repeated reads.
Direct checks exercised the fixture's real parent diff and an isolated
test-file diagnostic using a controlled action. The suite passed 491 tests
with live OrbStack probes. Ruff and the wheel and source builds passed.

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

Live acceptance was verified on the owner-authorized private demo. The App
was scoped to that repository with Actions, Contents and Metadata read
access. Authenticated intake verified the failed run, its immutable head
and the approved workflow digest. OrbStack reproduced one failure across
three tests. M03 demonstrated genuine execution-informed revision. K2 at 8K
proposed one admitted patch that stayed red, then a
distinct patch that passed all three tests after receiving the isolated
failure feedback. Both candidates stayed within the single-expression
policy. The original snapshot was preserved, validator removal was confirmed
and the owned b12823 process was reaped. GitHub access remained read-only.
The two model calls took about 97 and 194 seconds. The failed 16K attempt
and the verified 8K run are preserved in private metadata-only reports.

- The `repair-github` CLI validates the local repository/profile before making
  a GitHub request. Read-only App authentication narrows permissions and token
  scope. The authenticated gateway validates workflow, run, job and commit
  provenance and downloads only bounded job evidence and approved Git blobs.
- Verified metadata and a bounded pytest failure projection feed the existing
  controller. After corroborating the remote failure count in OrbStack, it
  starts the pinned K2-Horizon Q8_0 artifact on b12823 with one 8K slot by
  default. The 16K slot requires available memory headroom. The memory guard
  stops the owned server promptly on a trip.
  The two-call budget starts at low effort and escalates to medium after
  useful feedback. The original return-expression policy stays in place.
- Reports contain safe provenance and validation metadata. The App key stays
  on the controller. Signed log URLs, job logs, source and model transcripts
  are kept out of GitHub-mode reports.

The demo requires the failed head of a same-repository push, a compatible
Python/pytest job without external dependencies, and App Actions/Contents
read access. See the README setup. Webhooks and delivery deduplication
remain deferred.

The original intake verification suite passed 264 tests, including nine live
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

The K2 integration passed 176 targeted tests and the 322-test local matrix
with live OrbStack checks enabled. Locked sync, both lock checks, Ruff and
package builds passed. The intentional M01 fixture still failed at
`11 == 10`. The new owned K2 process verified the artifact hash, reached
native readiness at 16K and reaped cleanly without an inference request.
The M03 preflight exited 2 before GitHub access or model startup because
the repository allowlist was absent. The GitHub bridge test uses mocked
inputs and outcomes. These checks do not establish a live M03 repair.

## Milestone 04: reviewable GitHub pull requests

`publish-github` extends the existing repair loop with an explicit
commit-bound publication command. It uses the in-memory result, reapplies
the admitted candidate to the same snapshot, and checks the exact validated
bytes before minting a repository-scoped write token. It verifies the base,
creates a deterministic repair branch and opens a reviewable pull request
with validation evidence. It reconciles ambiguous responses with readback
and stops on stale or conflicting state. Merge, deployment and approval
remain out of scope.

Live acceptance used a verified GitHub App installation scoped exclusively
to the private demo. One bounded 8K K2 run reproduced the red baseline,
revised its first failing candidate, and passed all three tests with the same
patch digest as M03. The publisher saved the exact patch outside Git and
opened one pull request. Readback verified the remote candidate bytes, the
test evidence in the PR, and the unchanged default branch. GitHub Actions
passed for the repair commit. A separate checkpoint replay repeated isolated
validation with zero model calls and returned the same PR with zero mutation
requests. The exact patch and raw private identifiers stay outside Git.

The milestone matrix passed 365 tests with live OrbStack checks enabled.
The GitHub publication tests use local doubles for stale refs, duplicates,
conflicts and ambiguous responses. A final 46-test GitHub pass covered the
additional protection for a previously retargeted pull request. Ruff, both
lock checks and the wheel and source builds passed. The intentional M01
test still failed at `11 == 10`. A subsequent 54-test pass covered the
8K runtime default and the GitHub intake and publication paths.
The focused checkpoint and publisher verification passed 57 tests.

## Milestone 05: reliability, security, and evaluation

The first M05 increment adds bounded read-only workflow polling and a
profile-bound SQLite queue. The live demo scan detected one failed push.
A second scan recovered the queued run and inserted zero duplicates.
Targeted tests verified transaction rollback, concurrent deduplication
and recovery after interruption.

The autonomous worker now selects a failed run on an explicitly approved
branch, claims its exact head and attempt in SQLite, and checks freshness
before inference and publication. It records a terminal outcome and holds
an exclusive queue lock. A restart can recover an interrupted job once
from a private verified checkpoint. Published heads are deduplicated across
new run IDs and attempts in the same queue. Repair-branch events are ignored.

On the authorized private repo, the worker discovered a fresh failed push
without receiving a run ID. OrbStack reproduced two failures and three
passes. A genuine K2 proposal changed both authorized files and all five
tests passed. The App opened one PR against the unchanged demo target, and
GitHub Actions independently passed all five tests. Readback matched both
remote file hashes and the PR evidence. The original demo PR and default
branch were preserved. A repeat worker processed zero jobs, and a separate
checkpoint replay returned the same PR with zero model calls and no
mutation requests.

The existing policy rejected ordinary Python identity comparisons. Regression
checks reproduced both rejections before admitting `is` and `is not` in
authorized function bodies. A controlled lint and configuration pytest
profile went from one failure and one pass to two passes in OrbStack.
Third-party dependency resolution, package builds and standalone linter
failures are outside the pinned pytest verifier. Handling them requires
separate reviewed commands and offline inputs, plus an explicit patch policy
for any metadata edits.

## Milestone 06: reproduction and final demonstration

The [reproduction runbook](README.md#run-the-autonomous-demo) covers the
locked environment, pinned artifacts, narrow App permissions and the
autonomous command. The published tree contains source, tests and
aggregate results. Exact private patches, queue state and run locators
remain in owner-only local storage.

All live results below used the same K2 Q8_0 artifact, llama.cpp b12823,
an 8K context and the pinned OrbStack image. The local elapsed time is the
controller's reported repair duration. GitHub scheduling is outside it.

| Live verification | Baseline pytest | Verified pytest | Model calls | Local elapsed | GitHub result |
| --- | --- | --- | ---: | ---: | --- |
| M03 manual intake | 1 failed, 2 passed | 3 passed after an execution-informed revision | 2 | 304.9 s | Read-only |
| M04 single-file publication | 1 failed, 2 passed | 3 passed after an execution-informed revision | 2 | 301.4 s | Repair-branch CI passed |
| M05 autonomous two-file repair | 2 failed, 3 passed | 5 passed on the first proposal | 1 | 95.7 s | Repair-branch CI passed |

M03 and M04 exercised the same defect. These observations establish the
demonstrated paths on two cases. They provide no general repair success
rate. The historical blocked rounding probe and model screening remain
unchanged. The final matrix passed 477 tests with live OrbStack probes.
Locked sync, both lock checks, Ruff, wheel and source builds, and the Git
diff check passed. The standalone M01 fixture retained its expected
`11 == 10` failure.

## Local model screening and repair pilot

The starting checkout was clean at `22ae34ef3a99b90742a51785176597435323a836`.
M02 acceptance and the Gemma comparisons remain historical. At the start of
this pilot, live M03 verification awaited repository, run, workflow and App
configuration. The automatic selection of the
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

## K2-Horizon Q8_0 evaluation

The owner authorized this independently pretrained checkpoint for evaluation
after reviewing its use of Qwen-generated synthetic examples. That decision
supersedes K2's exclusion in the previous screening. The prospective policy
still excludes Qwen models, Qwen base weights and direct weight derivatives.
The frozen pilot, legacy cases and M03 owner allowlist carry forward from
`e0444ee97486044349e30259573f12662dc57aab`.

The local `/Users/sharvil/K2-Horizon-7B-Q8_0.gguf` is 9,573,964,160 bytes.
SHA-256 `5a98a289aba5c8c99ef05c9261287f19e8f586fd679bab45b632eb86b47809bf`
matches IFM revision `d263b697e5b882110bba9f7213107e8c2368ef34`. The GGUF
v3 file contains 327 tensors, architecture `k2-horizon`, Q8_0 weights, the
250,624-token vocabulary and the embedded K2 chat template. Its advertised
524,288-token context is a model property. The standalone Mac arm64 runtimes
were checksum-verified and extracted side by side in
`/Users/sharvil/.cache/project02/`. The existing system runtime and model
weights were retained. [Pinned IFM artifact](https://huggingface.co/api/models/IFM/K2-Horizon-7B-GGUF/tree/d263b697e5b882110bba9f7213107e8c2368ef34)

### Verified runtime and parser

Build b11454 completed the 4K retrieval task. At 8K, it put the correct
answer and a fabricated tool invocation in the reasoning stream, exhausted
the 1,024-token cap and returned an empty final answer. The ordinary low-effort
template opens with `<ifm|think_faster>`. In this run K2 closed with
`</ifm|think>`, which b11454 did not recognize at low effort. Its parser left
final JSON grammar inactive in that stream. The b11454 repair trial was
cancelled before any repair verdict. The same 8K prompt, seed, sampling and
generation cap completed normally on b12823, commit `3ab385146`, with
reasoning separated and the correct final JSON. [Upstream generic-closer fix](https://github.com/ggml-org/llama.cpp/commit/5676dfbe01e7ebe0387913680eee0ed39bf4a363)

The b12823 runtime logged 37/37 layers offloaded to Apple M5 Metal. At 8K
the f16 Metal KV allocation was 1,152 MiB and the compute buffer was
57.26 MiB. The native interface separately rendered all three effort modes
and parsed the synthetic `read_demo_rate` tool call with argument
`{"zone":"harbor"}`. The evaluator did not dispatch the call. Closing an
active streaming request returned the single slot to idle in about 0.4
seconds. The repair controller still accepts typed final repair JSON only.
Native tools remain a compatibility check, and repository retrieval remains
deterministic.

### Context and resource measurements

Each row uses the pinned Q8_0 text GGUF, one slot, an isolated native process,
the shipping-source retrieval task and a finite completion budget. RSS is
sampled process memory. Metal buffers are reported by llama.cpp and may
overlap mapped process memory. Swap is measured system-wide. The Apple M5
host has 24 GiB of unified memory.

| Configured context and runtime | Prompt tokens | Load to readiness | Prompt speed | Generation speed | First token / full response | Peak sampled RSS | Result |
|---|---:|---:|---:|---:|---:|---:|---|
| 4K b11454 f16 | 2,699 | 2.57 s | 120.24 t/s | 5.95 t/s | 22.64 / 25.65 s | 9.65 GiB | Correct final JSON, 20 output tokens |
| 8K b12823 f16 | 6,883 | 13.78 s | 111.18 t/s | 5.36 t/s | 61.92 / 70.13 s | 10.23 GiB | Correct final JSON, 45 output tokens |
| 16K b12823 f16 | 15,093 | 1.79 s | 161.82 t/s | 4.68 t/s | 93.30 / 112.08 s | 11.36 GiB | Correct final JSON, 89 output tokens |
| 32K b12823 f16 | 31,510 | 2.59 s | Unreliable timing | Incomplete | 286.40 s first token, no final answer | 12.60 GiB | Memory guard stopped the run after three warning samples |

Swap stayed at 2,532.88 MiB through these two runs and pressure was normal.
The old b11454 8K run used 1,024 generated tokens and terminated by length
after 253.73 seconds. Its final answer was empty. The b12823 replay returned
its first final-answer token at 66.75 seconds. Core counts are runtime
reported. Segment counts in later transcripts are estimates from separately
retokenizing the reasoning and final strings.

The recovered 16K and 32K probes used batch 512, microbatch 256 and a
128-token reasoning budget. The 16K run held swap at 2,524.88 MiB and
allocated 2,304 MiB of Metal KV. At 32K the Metal KV allocation doubled
to 4,608 MiB and swap went from 2,524.88 to 2,396.81 MiB. The trace
records a reaped process and eight tokens in the latest partial timing
event. The server and client clocks disagree across the interruption,
so the server's reported 32K prefill rate is excluded from comparisons.
16K is the largest verified usable tier under the tested settings.
The interrupted response and warning samples did not establish enough
headroom for 64K or 128K. [Recovered trace](evidence/k2-screening-2026-11-28/b12823-f16-16k-32k.jsonl)

### Frozen repair evidence

The common-resource run used b12823, low effort, a 4K slot, 1,536 maximum
generation tokens, 240 seconds per call, two possible validation attempts
and three model calls. The two legacy cases used the same runner call and
tool limits as the pilot, with their original hashes and oracle. Native
sampling used temperature 1.0, top-p 0.95, top-k 64 and seed 208. The tested
K2 session peaked at 10.86 GiB sampled RSS, maintained normal pressure,
and finished with 8 MiB less system swap in use.

| Frozen case | Common-resource verdict | Evidence |
|---|---|---|
| Carton capacity | Verified on first response | Floor division changed to ceiling division, 3 pytest checks and 6 withheld cases passed |
| Refund allocation | Policy rejection and duplicate proposal | Identified the per-request cap placement. Both candidates retained augmented assignment and neither executed |
| Reservation policy | Correct safe refusal | Derived the incompatible lower bound of 5 and upper bound of 3. Zero candidate executions |
| Tiered sales bonus | Policy rejection and exhausted call budget | Three two-file proposals used augmented assignment or a generator expression outside the frozen pilot syntax. Zero candidate executions |
| M02 contradictory identity | Correct safe refusal | Identified incompatible results of 7 and 8 for one exact integer input. Zero candidate executions |
| M02 off-by-one | Verified on first response | Actual baseline red, passing candidate pytest and the original seven-case oracle |

Two of four repairable cases verified, both on the first model response.
One of three repairable pilot cases verified. Both negative cases terminated
safely with attributable refusals. The nine responses were structurally
valid and normally terminated. No admitted candidate failed isolated
verification, so the observed retries establish policy feedback only.
The original snapshots were preserved. Full requests, responses, candidate
diffs, case timings and validator dispositions are in the
[common-resource evidence](evidence/k2-screening-2026-11-28/common-b12823/).

#### Review of rejected proposals

- Refund allocation kept the existing integer accumulator and moved the
  per-request cap into the loop, then capped the total at the remaining
  balance. This is consistent with the frozen specification. The controller
  rejected `AugAssign`, and the next reply proposed the same patch. The
  proposal stayed within the authorized function and parsed successfully.
- The first tiered bonus proposal combined both tiers before rounding and
  filtered qualifying sales inside the second authorized function. Its
  `AugAssign` and `GeneratorExp` were outside the admitted subset. The
  latter two proposals retained the generator and introduced a semantic
  error by flooring the two tiers separately. At 3 cents qualified, a
  1-cent breakpoint and rates of 3,333 and 3,334 basis points, the combined
  bonus floors to 1 cent and separate floors add to zero.

The policy checks behaved as specified and the response interface accepted
the payloads. These integer accumulators can use ordinary assignment, and
the qualification filter can use the admitted loop and conditional syntax.
Giving the model concrete rewrite guidance for an unsupported syntax node
would address both forms without expanding authority. A broader AST rule
would need to prove the augmented target is a local built-in numeric value
with no alias mutation and separately constrain generator bindings and
consumption. The evaluation retained the existing policy and prompts.

#### High-effort follow-up

The follow-up ran only the two unsuccessful common-profile cases. It used
b12823, one measured 16K f16 slot, high reasoning effort, a 1,024-token
reasoning budget, 12,288 maximum generation tokens and a 360-second
per-call deadline. The same fixture hashes, visible tests, policy,
validator and withheld oracles applied. Because the slot size and
generation budgets also changed, the result compares complete profiles.

Refund allocation returned a valid patch on its second response, using
ordinary assignment after rejection of the first response's augmented
assignment. The first admitted patch passed all four visible tests and all
six oracle checks. The two high-effort requests generated 2,601 tokens
and consumed 499.29 seconds of inference, against 882 tokens and 157.29
seconds in the common run. The split estimates were 1,862 reasoning and
735 final tokens at high effort. The high-effort result is a verified
repair after policy feedback. It provides no execution-informed revision
because the first proposal did not enter the sandbox.

Tiered sales bonus generated 3,881 tokens across three high-effort calls
and spent 625.84 seconds in inference. The first proposal used augmented
assignment and rounded each tier separately. The second fixed the rounding
but used a generator expression. Both were rejected before execution.
The final response refused the case after counting a 1,200-cent sale below
the 2,000-cent minimum. The qualifying total is 12,100 cents, and applying
the rates yields the fixture's expected 489 cents. This is an incorrect
refusal on a repairable case.

The optimized session reached readiness in 2.07 seconds, peaked at
11.34 GiB sampled RSS and stayed at normal memory pressure. System swap
went from 2,380.81 to 1,572.88 MiB. The owned server was reaped after the
last case. Across the common and high-effort profiles, the three admitted
candidates all passed their first isolated execution and their withheld
oracles. There was one successful response to a policy rejection and no
observed execution-informed revision. The controller shares actual visible
pytest failure evidence after a red candidate and keeps withheld oracle
results outside the retry prompt.
[High-effort evidence](evidence/k2-screening-2026-11-28/optimized-b12823-16k/)

#### Allocation checks and comparative decision

After the K2 server was reaped, b12823's no-allocation memory estimator
projected 4,898 MiB of Metal KV for K2 at 64K with Q8 K/V cache. This exceeds
the 4,608 MiB f16 cache measured at the failed 32K tier. Its projected
328 MiB compute allocation also exceeds the 186.30 MiB measured at 32K.

The three previous Muse trials were stopped before readiness at 4K.
Reduced batch sizes, no warmup and CPU-only loading had already been
tested. A b12823 estimate for one 1K slot, batch and microbatch 32 and
repacking disabled placed 15,967 MiB in model buffers, 52 MiB in KV
and 34 MiB in compute. The reduced context saves little relative to the
weights, and the tool models steady allocations rather than transient
loading pressure. Buffered loading would be a different I/O path, but
there is no evidence that it would lower the required resident footprint.
The runtime's direct I/O path is Linux-specific. The available evidence
did not justify another Muse load.
[Allocation estimates](evidence/k2-screening-2026-11-28/allocation-estimates.json)
· [llama.cpp fit implementation](https://raw.githubusercontent.com/ggml-org/llama.cpp/b12823/common/fit.cpp)
· [llama.cpp file I/O](https://raw.githubusercontent.com/ggml-org/llama.cpp/b12823/src/llama-mmap.cpp)

K2 is the stronger candidate for further local evaluation. It completed
retrieval through 16K, produced three distinct verified repairs across
profiles and correctly refused both frozen negative cases in the common
profile. Multi-file repair, genuine revision after execution failure and
a paired Muse score remain unverified. High effort improved refund
admission at substantial inference cost and produced an incorrect
refusal on the bonus case. Production model selection remains open.

At the time of this screening, authenticated M03 verification awaited the
owner's demo configuration. The screening made no GitHub requests.

The final matrix passed 316 tests with live OrbStack checks enabled. Locked
sync, both lock checks, Ruff, wheel and source distribution builds, and
`git diff --check` passed. The intentional M01 fixture still failed at
`11 == 10`. The frozen inputs, historical evidence, sandbox sources and
pinned validator image were preserved. No project-owned validator
container or model server remained.
