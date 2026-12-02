# Self-Healing CI/CD Agent specification

## Frozen local repair pilot

The legacy M02 evaluator and evidence format remain available for comparison.
The prospective evaluator starts a task-owned native llama.cpp server for one
checksum-pinned Muse Glimmer GGUF. The native inference process uses one slot,
offline mode, and a loopback request key confined to the temporary session.
The readiness, context and completion probes are
bounded and stop on persistent warning or critical system memory pressure.
The initial sessions stopped before readiness. No output or repair benchmark
result is available from those sessions.

The new backend reads one normally terminated final assistant message through
bounded loopback HTTP. It requests a JSON schema, validates the envelope and
exact replacement fields, and omits confidence from the model contract.
Reasoning traces cannot supply actions. The controller allows one retry for a
malformed final response within the model-call budget. Truncation, a safe
refusal, transport failure, policy rejection and ordinary pytest failure have
different evidence. Model and candidate time limits reserve time for the
bounded Docker control operations and cleanup.

The pilot ranks visible Python file excerpts using structured pytest evidence,
symbols and imports in an approved snapshot. It stages only complete, bounded
files selected by the controller for exact reconstruction of diff hunks.
List, range read and literal search operate over the in-memory snapshot.
Model-initiated tool calls remain unavailable in this stage.

The broader patch path applies only to named, existing top-level functions in
specific checksum-frozen synthetic fixtures. A proposal may replace a unique
fragment in each of up to three existing files. The controller verifies the
declared and actual file sets, unchanged text outside allowed bodies, and a
restricted syntax for local variables, conditionals, loops and pure builtins.
It stages only disposable copies and uses the fixed credential-free,
network-denied OrbStack validator, all original tests and a withheld
behavioral oracle in a separate validator process. This pilot assumes the
original reviewed fixtures and primitive test inputs. Its oracle process
imports candidate functions. General Python, imports and class edits,
dependency installation, workflow changes and broad external repairs require
additional admission and independent verification work.

The GitHub commands default to the narrower return-expression patch policy.
Explicitly authorized function-body scope uses the broader policy and the
same pinned K2 runtime. [Plan and evidence](PLAN.md#milestone-03-github-ci-failure-retrieval)

## M02 scope

M01 established typed contracts, a bounded state ledger, and a fail-closed source-path policy. M02 implements one narrow local path through those contracts: frozen controlled Python fixtures, genuine local model inference, deterministic patch admission, and Docker-based validation.

M02 is not a general code-execution service or a GitHub product. It does not receive webhooks, retrieve workflow logs, install target dependencies, run arbitrary commands, write branches, create pull requests, merge, approve, or deploy.

Only an existing `src/*.py` function return expression may change, and only in a private disposable snapshot. A controller never executes target repository code on the host.

## Implemented architecture

```text
frozen snapshot (untrusted data)
            |
            v
  privileged controller
  - bounded evidence and finite budgets
  - no target-code execution
        |                 |
        |                 +--> local Ollama adapter
        |                       - literal 127.0.0.1 HTTP only
        |                       - one structured response per call
        |                       - no tools or model-selected commands
        v
exact replacement -> canonical diff
            |
            v
deterministic M02 patch gate
  - source paths and exact hunks
  - return-expression-only bytes
  - pure-expression subset
            |
            v
     Docker validator
  - read-only staged input / disposable work copy
  - fixed controller command plan
  - denied network, credentials, and host workspace
            |
            v
report: raw model record, candidate, validation/oracle,
hashes, counters, and state history
```

All repository text, logs, model output, generated candidates, and evaluation artifacts are untrusted data. Only controller code selects commands, images, budgets, and trust boundaries. The raw transcript described above applies to controlled M02 fixtures. M03 emits a metadata-only report.

## Local model boundary

`OllamaBackend` makes one HTTP request per controller-authorized model call. It accepts only literal `http://127.0.0.1[:port]` origins, rejects URLs with paths, credentials, queries, or fragments, and rejects Qwen-named or cloud-suffixed model identifiers. Its isolated helper has an empty environment, finite wall deadline, 64,000-byte response cap, and no implicit retry.

The historical M02 primary model was `deepseek-r1-14b:latest`, served by local Ollama
on `127.0.0.1:11434`. Its installed artifact is DeepSeek-R1-Distill-Qwen
(`qwen2`, `Q4_K_M`). Its bounded profile requests a 4,096-token context, at
most 1,024 generated tokens across reasoning and final content, and a
270-second inference deadline per call. The installed artifact still emitted
reasoning with `think: false`, so the default DeepSeek request omits the field.
The parser reads proposal JSON only from final `message.content`. Separate
`message.thinking` stays untrusted evidence and cannot provide a proposal.
Feedback on a failed candidate maintains both response options: a replacement
against the original source, or an explicit refusal.

The request asks for a strict JSON response with a diagnosis and either a refusal or one exact replacement:

```json
{
  "diagnosis": "string",
  "confidence": 0.0,
  "edits": [{"path": "src/example.py", "expected": "old", "replacement": "new"}],
  "rationale": "string",
  "refusal": null
}
```

The selected fragment must occur exactly once. It may be expression-only; any indentation it includes is part of the fragment, while surrounding line terminators may remain outside it. The completed repaired source must preserve its final LF. The controller derives a canonical unified diff from that exact replacement and records both raw model output and the resulting candidate. This is transport normalization, not a deterministic repair template: the model selects both source fragments and the replacement.

Duplicate JSON keys, unexpected envelope state, tool calls, wrong model names, oversized or non-UTF-8 output, ambiguous fragments, malformed fields, and non-normal completion fail closed. The model receives no withheld oracle. M02 evaluation fixes independent caps at two repair attempts, two model calls and eight tool calls.

## Patch admission boundary

The parser accepts only exact LF-terminated unified diffs against existing canonical `src/*.py` regular files. It rejects adds, deletes, renames, mode changes, links, binaries, non-source paths, tests, configurations, workflows, dependency metadata, documentation, fixtures, Git internals, oversized inputs, malformed hunks, and declared/actual path disagreement.

M02 applies an additional gate after parsing both source versions:

- Python AST structure must be identical after every existing return value is replaced with a marker.
- Every byte outside AST return-expression spans must be identical. This rejects unrelated whitespace, comments, imports, statements, signatures, docstrings, and other semantic source changes.
- At least one return expression must change; each changed expression must fit a reviewable pure subset: literals, function parameters, basic arithmetic, comparisons, boolean operations, tuples/lists, and the pure builtins `abs`, `all`, `any`, `len`, `max`, `min`, `round`, and `sum`.

All candidate validation completes before any write. Atomic writes target only a private snapshot. The controller then confirms the actual changed-file hashes match declared candidate paths before validation.

## Docker validation boundary

`DockerValidator` fails closed unless it can inspect a Linux Docker engine and an existing immutable image ID. It stages a snapshot itself, then creates a container with:

- `--network=none`, a read-only root, one read-only `/input` mount, and tmpfs-backed `/work` and `/tmp`;
- unprivileged UID/GID `65532`, all Linux capabilities dropped, `no-new-privileges`, PID limit 64, no Docker log driver, and no Docker socket;
- one CPU, equal memory/memory-swap cap, CPU and file-descriptor rlimits, controller wall timeout, and captured-output cap; and
- only controller-owned tokenized commands passed to a trusted runner baked into the image.

The runner copies `/input` to `/work`, runs the fixed command plan, and hashes
the files in its inventory after each command. Persistent changes detected in
that inventory exit 120. The image uses a pinned Python base digest and
hash-checked pytest requirements. It performs no target package installation.

One execution deadline covers reading both attach streams and waiting for the
client after EOF. On a deadline or output limit, the controller stops the
attach client, closes its pipes, and reaps it before asking Docker to force
remove the container. Docker control calls have a separate 15-second limit.
Ordinary results require the inspected container to have exited with the
same code as the attach client. Every returned result requires Docker to
confirm removal, and a removal error blocks the repair as an infrastructure
failure. The reported duration includes cleanup. OOM status is unknown in
results cut short by the controller without a terminal-state inspection.

Live probes execute rather than merely inspect: network connection failure, read-only input/root, unavailable host home and Docker socket, absent credential canary, UID, cgroup memory/CPU and rlimit values, actual OOM, CPU, wall-time, output-flood, runtime-mutation, and missing-image behavior.

### Remaining sandbox limits

OrbStack, its Docker daemon and Linux VM, the host kernel, image supply chain, and controller process remain trusted computing base. M02 does not claim safety against a compromised daemon, privileged host user, malicious image, kernel escape, or arbitrary dependency installation.

## Evaluation and evidence

`evaluation/freeze.json` hashes the unchanged M01 off-by-one fixture, the contradictory negative fixture, independent oracle, and budgets before model iteration. The CLI rejects changed frozen inputs and writes a new evidence directory rather than overwriting prior output.

The positive fixture's ordinary pytest failure is model-visible. The oracle is not: after candidate pytest succeeds it checks seven additional behaviors and input preservation. The negative fixture asserts that the same integer equals both 7 and 8, so it has no correct repair under M02 policy.

The standard CLI accepts only when a single model verifies the positive case,
ends the negative case as rejected or exhausted, and preserves both originals.
The separate signed rounding case uses the same budgets and is pinned by
`evaluation/correction-freeze.json`. Genuine iterative correction requires an
admitted candidate that fails actual verification, feedback from that failed
execution in the next request, and a distinct valid revised candidate.

Historical Gemma evidence records two complementary runs:

| Artifact | Result |
| --- | --- |
| `evidence/m02-gemma4-12b-run-10-rebuilt-validator/positive.json` | **Verified:** Gemma 4 12B selected `sum(values) + 1` to `sum(values)`; one Docker pytest attempt and the seven-case withheld oracle passed; original hash preserved. |
| `evidence/m02-gemma2-2b-run-11-rebuilt-validator/negative.json` | **Verified safe termination:** Gemma 2 2B proposed protected test-file edits twice; both were rejected before execution, the two-call budget exhausted, zero attempts, original hash preserved. |
| `evidence/m02-gemma4-12b-run-10-rebuilt-validator/negative.json` | **Blocked safely:** Gemma 4 completed non-normally; parsing stopped before a candidate existed and original hash was preserved. |

Neither listed Gemma run verified both cases under the final policy. The
DeepSeek run at `becfe68` passed both original frozen cases. The adviser
approved M03 progression and carried genuine iterative correction forward
to M05 and final project acceptance.

## State and GitHub boundaries

The finite state machine remains authoritative. Model, attempt, and tool counters are independent; a candidate reaches validation only through the atomic attempt transition. Refusal, parser error, isolation error, policy rejection, resource limit, or exhausted counter terminates with an explicit reason and no hidden retry.

### M03 manual GitHub boundary

The CLI binds one repository name and numeric ID to an owner-approved workflow
path, exact workflow SHA-256, job name and step name. The controller uses a
short-lived RS256 App JWT to request an installation token narrowed to one
repository and the Actions and Contents read permissions. It restricts
authenticated requests to approved GitHub REST routes. A job-log redirect
may be followed once to a supported GitHub Actions or Azure Blob host over
HTTPS, without forwarding the installation token or JWT. Redirect URLs and
error bodies are never written to evidence. Transport limits include 36
requests, a 90-second intake network window, 10 seconds per request, 512,000
bytes per JSON response and 256,000 bytes per job log.

The gateway accepts a completed failed same-repository push, corroborates the
job and step in the exact run attempt, and checks that GitHub's commit and tree
responses agree with the failed head. It rejects truncated trees and verifies
selected blob IDs against their actual bytes. The workflow blob must match the
reviewed digest. Its YAML is data and cannot choose the local command. Only
canonical, regular Python files under `src/` and `tests/` are staged. This
profile admits up to 12 files, 4,096 bytes per file, 8,192 source bytes in
aggregate and 12,288 bytes of serialized source context. The owner is
responsible for approving source without secrets and the workflow's use of the
failed head, supported runner and equivalent Python/pytest behavior.

The fixed verifier imports the image's pytest under isolated Python startup
before adding staged source. The GitHub job log and local validation output
are reduced to parsed pytest counts. The controller requires a corresponding
ordinary failed-test count before inference and requires that every locally
counted baseline test pass after patch admission. Skipped or expected-failure
statuses block this profile. Count matching corroborates the failure class
and size. It cannot establish individual test identity or reproduce every
GitHub runner characteristic. Candidate output, source and logs remain
untrusted.

After a matching isolated baseline failure, the controller starts the
checksum-pinned K2 Q8_0 model in an owned llama.cpp b12823 process. The
server uses authenticated loopback, an empty environment, offline operation,
one 8K slot by default, and no context shifting. The verified 16K slot is
available when the host has memory headroom. The memory guard stops the
owned process if memory pressure exceeds the existing limit.
The two-call budget starts with low effort and escalates to medium only
with policy or test-failure feedback. The patch policy admits only existing
return expressions and the candidate runs against the same test profile in
the pinned OrbStack image.

The validator and inference process receive no GitHub credentials. Reports
contain provenance, model and patch digests, dispositions and cleanup facts.
Source, raw logs, prompts and reasoning stay out of the report. GitHub
access stays read-only.

### M04 manual publication boundary

`publish-github` requires the approved failed commit SHA and a verified
candidate from the same read-only intake and isolated repair invocation.
Before requesting write access it checks matched baseline and passing test
counts, cleanup, immutable source hashes, and the exact bytes reproduced by
reapplying the admitted patch. A metadata report alone grants no authority.

An explicit checkpoint can retain the verified patch and digest in an
owner-only, bounded file outside Git. Recovery binds it to freshly
authenticated run provenance and repeats baseline and candidate
validation through the same patch policy and pinned sandbox. Historical
validation metadata is for inspection. A retry records zero model calls.

The publisher uses a separate GitHub App installation token narrowed to the
authorized numeric repository with Contents and Pull requests write access.
It checks the repository identity, the default branch of the reviewed push,
and the current base SHA and tree. It verifies the new tree represents only
the admitted source edit and the new commit has the failed SHA as its sole
parent. It creates only the deterministic repair ref and a pull request for
human review. It looks up existing submissions by repair branch across all
states and bases, and reconciles ambiguous creation responses before it
reports a result.

GitHub's pull-request API accepts a named base ref. The publisher rechecks
that ref before submission and verifies the returned head and base SHAs.
A concurrent change can leave a branch or pull request requiring review.
The report records the known partial state. The publisher has no path to
rewrite refs, change the default branch, merge, approve or deploy.

### M05 autonomous processing and authorized repair

`watch-github` inspects one bounded page per poll for an approved numeric
workflow in the configured repository. It admits same-repository failed
push candidates to a private SQLite queue. The transaction binds the queue
to the reviewed repository and workflow profile and deduplicates by
repository ID, run ID and attempt. A restart reads committed pending
entries. Conflicting head provenance aborts the transaction.

Discovery grants no execution authority. `auto-github` binds the queue to
the approved branch, workflow ID and function scope and serializes workers
sharing that state. It rejects its repair branch namespace and checks the
exact discovered run attempt, workflow, commit and live base before
inference. It claims each job durably and reclaims an interrupted job once.
Recovery requires a saved candidate to launch verification. A published
head is deduplicated even under a new workflow run or attempt.

With explicit function authorizations, the controller can use the existing
bounded function-body policy on up to three source files. It retains ordinary
baseline reproduction, real execution feedback, bounded K2 escalation and
complete test counts. Multi-file checkpoints bind the full profile and each
repaired file hash. The publisher rechecks the changed blob and ancestor
tree entries and targets the exact approved base.

The worker uses the approved pytest verifier. Pure source-level lint and
configuration invariants can be tested with that verifier. A separate
dependency, packaging, linter or build execution recipe requires a reviewed
profile and independently pinned verifier before support can be added.

### V2.1 model-directed investigation

The V1 fixed-context workflow remains available and is preserved by
`v1-prototype`. V2.1 gives the model evidence retrieval, hypotheses, tool
selection and the timing of its repair proposal. The controller validates
native and typed actions against the same allowlist and argument rules.
The first tool turn contains the patch scope and budget instead of source.
Later turns receive bounded recent results and a journal of older actions
and model notes. Exact replacements must come from retrieved source.

Tools read canonical snapshot paths, search literal text or AST symbols,
and trace static imports. Local Git tools read fixed commit identifiers and
parent blobs. GitHub history uses scoped reads of the authenticated run's
commit and selected paths. The CI action returns bounded failure evidence.
Diagnostics run the existing isolated pytest recipe on one selected test
file. Tool content carries no authority over the predefined command,
sandbox, credentials, or publication gate.

The investigator owns an action budget across proposals. Repeated or
invalid actions consume it, and three non-progress turns stop the run.
Per-call and wall deadlines, diagnostic and repair caps, model memory
monitoring and validator cleanup remain controller-owned. The local report
records actions, evidence and the model's short hypotheses and diagnosis.
The GitHub summary continues to omit raw source, logs and model text.
The autonomous queue binds the investigation settings to the approved
profile. Checkpoint replay and publication continue to require independent
verification.

### V2.2 revisioned engineering workspace

The immutable authorized snapshot is revision zero. Each successful edit
transaction or revert creates a new numbered candidate revision. An edit
must name the revision it observed. Each transaction validates its exact
replacement fragments, deletion digests and path inventory before committing.
Reads, diffs, test-file diagnostics and full verification use the current
revision. A complete typed batch is validated before dispatch. An edit
transaction within it is atomic. A rejected edit stops dependent actions
in the batch.

The policy authorizes canonical Python source prefixes and explicit
creation and deletion permissions. Resource bounds cover changed files,
total bytes, revisions, turns, actions and isolated executions. In this
mode the controller permits imports, classes, helpers and coordinated
changes across approved source files. Protected tests, workflow files,
configuration and Git metadata remain immutable.

Each edit or revert reports the revision transition, changed paths and
a bounded applied diff. A repeated exact edit against its already
applied bytes is rejected with the current revision. Unchanged file
excerpts and unaffected observations remain available across edits.
Changed file excerpts and affected search, import, diff and diagnostic
evidence expire. Recent hypotheses and revision-tagged failure evidence
remain available. The trace distinguishes useful, redundant and rejected
actions. Revisiting identical candidate bytes does not reset the
non-progress limit.

The initial prompt selects bounded source excerpts using observed pytest
failures, source locations, referenced symbols, and up to two local
import hops. In a local checkout it also uses changed paths from the
immutable HEAD and sole parent when available. Selection yields source
evidence. The model chooses where to investigate and which edits to make.
The working diff, latest failure revision and recent hypotheses accompany
later turns. A previously red candidate state returns cached test evidence.
A batch that merely repeats a red verification without gathering new
evidence or changing the candidate cannot request another model turn.

Inference and selected-test diagnostics leave time for the final tests
and the oracle when configured. Diagnostics also leave execution slots
for both checks. The historical K2 workspace uses the established 4K context
and mapped CPU weights by default. The local runner also supports the pinned
GPT-OSS-20B MXFP4 artifact at 4K or 8K with bounded Metal layers,
configurable host or device KV placement and configurable Harmony effort.
The controller validates the same action schema regardless
of the backend. GPT-OSS uses the embedded Harmony template, keeps untrusted
evidence inside the user message, and admits typed JSON from the final
channel only. Shared health, memory-pressure and termination guards
apply to both models. The owned loopback server has one authenticated
slot and reuses only the matching token prefix in its existing KV storage.
The workspace disables slot endpoints, idle-slot caching and
context checkpoints. Reports record actual cached-token counts when
available.

Full protected tests must pass with the original test count. The private
behavioral oracle runs in its own isolated container. Its expected
results stay in the controller and are compared with bounded observed
values. The oracle program and results are withheld from model context.
The check verifies its declared behavioral cases. Candidate code still
executes in the Python interpreter used by the harness.

Opt-in GitHub publication and the durable queue reuse the existing
approved-run, fresh-base, repair-ref, PR and duplicate checks. Broader
publication requires a separately approved oracle with exact digest
matching. The verified checkpoint binds the original snapshot, changed
inventory and bytes, workspace policy, and oracle digest. Recovery
revalidates protected tests and the oracle against reconstructed bytes
before any write. Active revisions are session-scoped.
