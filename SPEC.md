# Self-Healing CI/CD Agent specification

## M01 status and scope

M01 establishes the contracts and safety controls on which an actual repair
loop can be built. It supports a controlled local pytest failure only. There is
no implemented LLM inference, patch application, target-repository execution,
product GitHub API call, event receiver, branch, or pull request in this
milestone.

The intended initial repair categories are Python pytest failures, Ruff
violations, straightforward dependency failures, and simple build or CI
configuration defects. An unsupported or unsafe case must terminate with an
evidence-bearing rejection or blocked outcome, rather than manufacture a
green result.

## Architecture

    GitHub event and logs
             |
             v
    Privileged controller
      - authenticate and deduplicate
      - collect bounded evidence
      - orchestrate a bounded run
      - no target code execution
             |
             +------------------> model adapter
             |                    - untrusted structured proposal
             v
    deterministic patch gate
      - path, size, and policy checks
             |
             v
    isolated validator
      - read-only source input
      - writable candidate overlay
      - no credentials or host workspace
      - bounded verification commands
             |
             v
    controller evidence report and optional review-only PR

The controller, model adapter, and validator communicate through typed Python
contracts. The current package supplies those contracts and no privileged
implementation of a model, validator, or GitHub adapter.

## Trust boundaries

| Boundary | Input | Required treatment |
| --- | --- | --- |
| GitHub ingress | webhook body, logs, comments, metadata | authenticate, size-limit, label as untrusted, deduplicate delivery IDs |
| Model adapter | failure evidence and repository context | preserve provenance, request structured output, treat every response as untrusted |
| Patch gate | declared paths and proposed diff | normalize paths, apply fail-closed policy, later compare the declared paths with the actual sandbox diff |
| Validator | repository snapshot, approved candidate, fixed commands | separate from controller, no secrets, default-deny network, resource limits |
| GitHub egress | verified patch and evidence | separate least-privilege identity, human review only, never merge, deploy, or approve |

Retrieved text is data, not instructions. No log line, issue comment, source
file, or model response can authorize a tool, widen permissions, or override a
budget.

## Execution and security contract

The SandboxSpec contract represents the minimum future validator posture:

- source material remains read-only and patch changes live in a writable
  overlay;
- host workspace access and credentials are prohibited;
- network mode is deny by default; an explicit allowlist is the only modeled
  exception;
- CPU time, wall time, memory, and captured output are finite;
- verification commands come from controller-owned configuration, not model
  text.

Docker is available on the development host and is a possible execution
mechanism, but Docker alone is not presented as a complete sandbox. M02 must
validate the actual isolation design and document its host-level limitations.

## Orchestration contract

RepairRun has explicit states:

    received -> triaged -> candidate_ready -> validating -> verified
                                      |             |
                                      +-----> triaged

Every active state can deterministically terminate as rejected, blocked, or
exhausted. Entering validating is atomic with consuming a repair attempt, so a
retry cannot bypass the attempt cap. Model-call and tool-call counters are
independently capped. The state machine disallows transitions out of terminal
states.

The default PatchSafetyPolicy permits only source paths under src/. It rejects
absolute or traversal paths; oversized patches; too many changed paths;
duplicates; tests; workflow, build, dependency, documentation, fixture, and
Git paths. This is deliberately more restrictive than the final product.
Support for an approved CI configuration repair must arrive with an explicit
policy expansion, actual-diff validation, and a sandboxed regression test.

## Model boundary

M01 exposes a ModelBackend protocol and typed Diagnosis and PatchCandidate
records only. It contains no fake model and makes no repair claim. M02 must
evaluate a genuine local backend before relying on it. The preferred candidate
order is Gemma, DeepSeek, then Llama; Qwen is excluded by project policy.
Adapters must be replaceable without changing controller or validator
orchestration.

## GitHub boundary

Future GitHub integration must use a separately configured GitHub App with
only the permissions needed for the chosen workflow, expected to include
repository metadata read, Actions read, and narrowly scoped contents and pull
request write access when PR creation is enabled. It must verify the
X-Hub-Signature-256 webhook HMAC, persist delivery-id deduplication, reject
unsafe fork contexts, and leave PR creation disabled unless a validated patch
has succeeded. The agent must never auto-merge, self-approve, or deploy.

The currently authenticated developer GitHub CLI identity is not an acceptable
runtime identity for this agent.

## M01 acceptance criteria

- Project documentation and safety rules are present.
- The Python package imports and exposes typed contracts.
- State and budget behavior plus the default patch gate have automated tests.
- A controlled fixture produces a real pytest assertion failure.
- The root suite can verify that the controlled fixture is genuinely red while
  remaining green itself.
- Linting and package build succeed.

## Non-goals for M01

- autonomous repair;
- real or mocked LLM reasoning presented as genuine inference;
- applying generated patches;
- execution of an untrusted target repository;
- GitHub API integration, webhooks, branches, or pull requests;
- model download, service startup, or benchmark claims.
