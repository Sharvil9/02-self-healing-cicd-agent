"""One bounded local repair cycle; every code execution goes to the validator."""

from __future__ import annotations

import hashlib
import json
import keyword
import re
import tempfile
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from .ci_logs import pytest_failure_count, pytest_failure_counts, pytest_pass_count
from .contracts import FailureEvidence, PatchCandidate
from .investigation import Investigator
from .isolation import SandboxSpec, ValidationRequest
from .llama_model import LlamaMalformedResponse
from .model import ModelError
from .patches import (
    PatchRejected,
    _pilot_regions,
    _validate_source_path,
    apply_pilot_candidate,
    apply_repair_candidate,
)
from .policy import PatchSafetyPolicy
from .repository_context import RepositoryContext
from .sandbox import DockerValidator
from .state import RepairBudget, RepairBudgetExceeded, RepairRun, RepairState
from .workspace import hashes, read_snapshot, write_snapshot

PYTEST = ("python", "-m", "pytest", "-q", "-p", "no:cacheprovider")
# Import the image's pytest before allowing imports from the staged source.
CI_PYTEST = (
    "python",
    "-I",
    "-B",
    "-c",
    "import sys, pytest; sys.path.append('/work/src'); "
    "raise SystemExit(pytest.main(['-q', '-p', 'no:cacheprovider', "
    "'--rootdir=/work', '--import-mode=importlib', 'tests']))",
)
RETRY_GUIDANCE = (
    "\nIf a safe repair exists, propose one replacement against the original source context. "
    "If no safe repair exists, return edits=[] and a nonempty refusal explaining why."
)
PILOT_RETRY_GUIDANCE = (
    "\nIf a safe repair exists, propose the complete set of replacements against the original "
    "source, with one exact edit per file. Otherwise use edits=[] and explain the refusal."
)
# Six 15-second Docker control calls plus the 2-second attach reap.
VALIDATION_CONTROL_SECONDS = 92


def _failure_projection(output: str, sources: Mapping[str, str]) -> str:
    nodes = re.findall(r"(?m)^FAILED (tests/[\w./-]+\.py(?:::[\w]+){1,3})(?:\s|$)", output)
    matched = [node for node in nodes if node.split("::", 1)[0] in sources][:12]
    return json.dumps({
        "failed_nodes": matched, "failed_count": pytest_failure_count(output),
        "passed_count": pytest_pass_count(output),
    })


@dataclass(frozen=True, slots=True)
class PilotRepair:
    """Controller-owned settings accepted only by the frozen local evaluator."""

    expected_failures: int
    deadline_seconds: int
    functions: Mapping[str, frozenset[str]]


def _validate_authorized_functions(
    original: Mapping[str, bytes], functions: Mapping[str, frozenset[str]],
) -> None:
    if not 1 <= len(functions) <= PatchSafetyPolicy().max_changed_files:
        raise ValueError("function-body repair requires one to three authorized source files")
    for path, names in functions.items():
        _validate_source_path(path)
        if (
            path not in original
            or not isinstance(names, frozenset)
            or not names
            or any(
                not isinstance(name, str) or not name.isidentifier() or keyword.iskeyword(name)
                for name in names
            )
        ):
            raise ValueError("function-body repair requires names in existing source files")
        try:
            _, bodies = _pilot_regions(original[path].decode("utf-8"), names)
        except (SyntaxError, UnicodeError, PatchRejected):
            raise ValueError("cannot authorize unsupported Python function bodies") from None
        if bodies.keys() != names:
            raise ValueError("authorized function must be an existing top-level function")


def repair_repository(
    repository: Path,
    model,
    *,
    image: str = "self-healing-ci-validator:m02",
    budget: RepairBudget | None = None,
    oracle: str | None = None,
    validator_factory=DockerValidator,
    spec: SandboxSpec | None = None,
    ci_failure: FailureEvidence | None = None,
    expected_failed_count: int | None = None,
    pilot: PilotRepair | None = None,
    saved_candidate: PatchCandidate | None = None,
    authorized_functions: Mapping[str, frozenset[str]] | None = None,
    local_pytest: bool = False,
) -> dict:
    """Return evidence; never write to the original repository or retry transport failures."""
    replaying = saved_candidate is not None
    if replaying and (
        (ci_failure is None and not local_pytest)
        or model is not None or pilot is not None or oracle is not None
    ):
        raise ValueError("saved candidate requires a pinned pytest recipe and no model or oracle")
    if authorized_functions is not None and (
        ci_failure is None or (model is None and not replaying)
        or pilot is not None or oracle is not None
    ):
        raise ValueError("function-body scope requires GitHub verification without an oracle")
    if ci_failure is not None and (
        ci_failure.workflow_run_id is None
        or type(expected_failed_count) is not int
        or expected_failed_count <= 0
    ):
        raise ValueError("GitHub repair requires a verified run and ordinary pytest failure count")
    if pilot is not None and (ci_failure is not None or pilot.expected_failures <= 0 or not oracle):
        raise ValueError("pilot repair requires a frozen local failure and its independent oracle")
    started = time.monotonic()
    investigator = model if isinstance(model, Investigator) else None
    run = RepairRun(
        ci_failure.delivery_id if ci_failure else "local-evaluation", budget or RepairBudget()
    )
    report: dict = {
        "schema": 1,
        "model": model.model if model is not None else None,
        "attempts": [],
        "inference": [],
        "rejected_proposals": [],
    }
    if replaying:
        report["candidate_source"] = "checkpoint"
    original = read_snapshot(repository)
    if authorized_functions is not None:
        _validate_authorized_functions(original, authorized_functions)
    body_functions = pilot.functions if pilot else authorized_functions
    report["original_sha256"] = hashes(original)
    snapshot_digest = hashlib.sha256(
        json.dumps(report["original_sha256"], sort_keys=True).encode()
    ).hexdigest()
    revision = ci_failure.commit_sha if ci_failure else snapshot_digest
    commands = (CI_PYTEST if ci_failure or pilot or local_pytest else PYTEST,)
    sentinel = PatchCandidate("baseline (no patch)", (), "capture failure", "controller")
    spec = spec or SandboxSpec(
        wall_timeout_seconds=20,
        cpu_timeout_seconds=10,
        memory_limit_mb=256,
        max_output_bytes=32_768,
    )

    def time_left() -> float:
        return pilot.deadline_seconds - (time.monotonic() - started)

    def validate(snapshot, candidate, selected_commands):
        execution = spec
        if pilot or investigator:
            left = time_left() if pilot else investigator.deadline - time.monotonic()
            remaining = int(left - VALIDATION_CONTROL_SECONDS)
            if remaining <= 0:
                raise RuntimeError("repair deadline cannot reserve bounded validation and cleanup")
            execution = replace(
                spec, wall_timeout_seconds=min(spec.wall_timeout_seconds, remaining)
            )
        run.consume_tool_call()
        return validator_factory(snapshot, image=image).validate(
            ValidationRequest(revision, candidate, selected_commands, execution)
        )

    try:
        with tempfile.TemporaryDirectory(prefix="self-healing-ci-") as temporary:
            root = Path(temporary)
            run.consume_tool_call()
            baseline = root / "baseline"
            write_snapshot(original, baseline)
            failure = validate(baseline, sentinel, commands)
            report["baseline"] = asdict(failure)
            local_log = failure.stdout + "\n" + failure.stderr
            reproduced = True
            baseline_test_count = None
            if ci_failure or pilot or local_pytest:
                counts = pytest_failure_counts(local_log)
                local_failures = None if counts is None else counts[0]
                baseline_test_count = None if counts is None else sum(counts)
                expected = (pilot.expected_failures if pilot else
                            expected_failed_count if ci_failure else local_failures)
                reproduced = counts is not None and local_failures == expected
                if ci_failure:
                    report["ci_baseline_failed_count"] = local_failures
                    report["ci_baseline_test_count"] = baseline_test_count
                    report["ci_reproduced"] = (
                        reproduced and failure.exit_code == 1
                        and not failure.timed_out and not failure.output_limited
                    )
            if (
                failure.passed
                or failure.exit_code != 1
                or failure.timed_out
                or failure.output_limited
            ):
                run.transition(RepairState.BLOCKED, "baseline must be an ordinary pytest failure")
            elif not reproduced:
                reason = (
                    "isolated baseline did not reproduce CI" if ci_failure
                    else "isolated baseline failure count differed"
                )
                run.transition(RepairState.BLOCKED, reason)
            elif model is None and not replaying:
                run.transition(RepairState.BLOCKED, "no model approved for this repair mode")
            else:
                run.transition(RepairState.TRIAGED, "isolated baseline failure captured")
            feedback = ""
            # Raw target files are data only. Exclude README solution clues and oracle.
            sources = {
                name: data.decode("utf-8")
                for name, data in original.items()
                if name.endswith(".py") and name.startswith(("src/", "tests/"))
            }
            if pilot:
                context = RepositoryContext(original)
                selected = context.select(local_log)
                # Exact hunk offsets require the full revealed file. Skip files for
                # which the selector could only provide a partial excerpt.
                sources = {
                    item.path: item.text for item in selected
                    if item.start_line == 1 and item.text == sources[item.path]
                }
                report["repository_context_paths"] = list(sources)
                report["invalid_responses"] = []
            retry_guidance = PILOT_RETRY_GUIDANCE if body_functions else RETRY_GUIDANCE
            seen_patches: set[str] = set()
            if ci_failure:
                evidence = replace(
                    ci_failure,
                    log_excerpt=ci_failure.log_excerpt
                    + f"\nIsolated pytest reported {expected_failed_count} failed test(s).",
                )
                if authorized_functions is not None:
                    scope = {path: sorted(names) for path, names in authorized_functions.items()}
                    evidence = replace(
                        evidence,
                        log_excerpt=(
                            evidence.log_excerpt
                            + "\nOperator-authorized function bodies: "
                            + json.dumps(scope, sort_keys=True)
                        ),
                    )
            else:
                evidence = FailureEvidence(
                    "local-evaluation",
                    repository.name,
                    revision,
                    None,
                    "python -m pytest -q",
                    (failure.stdout + failure.stderr)[-16_000:] or "pytest exited 1",
                )
            if investigator and not run.is_terminal:
                def diagnostic(path: str, _remaining: float) -> str:
                    recipe = (*CI_PYTEST[:-1], CI_PYTEST[-1].replace("'tests']", repr(path) + "]"))
                    result = validate(baseline, sentinel, (recipe,))
                    if result.metadata.get("cleanup_confirmed") is not True:
                        raise RuntimeError("diagnostic cleanup could not be confirmed")
                    if result.timed_out or result.output_limited:
                        return "Isolated diagnostic reached its resource limit."
                    output = result.stdout + "\n" + result.stderr
                    return _failure_projection(output, sources) if ci_failure else output[-2400:]

                scope = (
                    json.dumps({path: sorted(names) for path, names in body_functions.items()})
                    if body_functions else "one existing source return expression"
                )
                baseline_evidence = (
                    ci_failure.log_excerpt + "\n" + _failure_projection(local_log, sources)
                    if ci_failure else local_log
                )
                investigator.prepare(original, baseline_evidence, scope, diagnostic)
            while not run.is_terminal:
                if run.attempts_used >= run.budget.max_attempts:
                    run.transition(RepairState.EXHAUSTED, "repair attempt budget exhausted")
                    break
                if replaying:
                    candidate = saved_candidate
                else:
                    run.consume_model_call()
                    if pilot:
                        try:
                            response = model.repair(
                                evidence, sources, feedback=feedback,
                                remaining_seconds=time_left() - VALIDATION_CONTROL_SECONDS,
                            )
                        except LlamaMalformedResponse as error:
                            if (
                                report["invalid_responses"]
                                or run.model_calls_used >= run.budget.max_model_calls
                            ):
                                raise
                            report["invalid_responses"].append({
                                "error": str(error), "response": error.raw_response,
                                "request_json": error.request_json,
                            })
                            feedback = (
                                feedback
                                + "\nReturn one complete final JSON object matching the schema."
                            )[-16_000:]
                            continue
                    else:
                        response = model.repair(evidence, sources, feedback=feedback)
                    report["inference"].append(asdict(response))
                    if response.refusal is not None:
                        run.transition(RepairState.REJECTED, response.refusal)
                        break
                    candidate = response.candidate
                if candidate is None:
                    raise ValueError("model returned neither candidate nor refusal")
                if pilot and candidate.patch in seen_patches:
                    run.transition(RepairState.EXHAUSTED, "model repeated an equivalent patch")
                    break
                seen_patches.add(candidate.patch)
                run.consume_tool_call()
                workspace = root / f"attempt-{run.model_calls_used}"
                write_snapshot(original, workspace)
                try:
                    if body_functions:
                        apply_pilot_candidate(workspace, candidate, body_functions)
                    else:
                        apply_repair_candidate(workspace, candidate)
                except PatchRejected as error:
                    report["rejected_proposals"].append(
                        {
                            "candidate": asdict(candidate),
                            "reason": str(error),
                        }
                    )
                    if replaying:
                        run.transition(RepairState.REJECTED, "saved candidate rejected by policy")
                        break
                    feedback = (
                        "Previous proposed patch was rejected before execution: "
                        + str(error)
                        + retry_guidance
                    )[-16_000:]
                    continue
                after = hashes(read_snapshot(workspace))
                if after.keys() != report["original_sha256"].keys():
                    raise PatchRejected("patch changed the source file inventory")
                changed = {name for name in after if after[name] != report["original_sha256"][name]}
                if changed != set(candidate.changed_paths):
                    raise PatchRejected("actual modified files differ from declared paths")
                run.transition(RepairState.CANDIDATE_READY, "strict patch application passed")
                run.start_attempt()
                validation = validate(workspace, candidate, commands)
                entry = {
                    "candidate": asdict(candidate),
                    "validation": asdict(validation),
                    "candidate_sha256": after,
                }
                report["attempts"].append(entry)
                if validation.timed_out or validation.output_limited:
                    run.transition(RepairState.BLOCKED, "validator resource limit exceeded")
                    break
                candidate_log = validation.stdout + "\n" + validation.stderr
                if ci_failure or pilot or local_pytest:
                    if validation.passed:
                        passing = pytest_pass_count(candidate_log)
                        if passing is None or passing != baseline_test_count:
                            run.transition(
                                RepairState.BLOCKED, "candidate pytest pass not corroborated"
                            )
                            break
                    else:
                        failing = pytest_failure_count(candidate_log)
                        if validation.exit_code != 1 or failing is None:
                            run.transition(
                                RepairState.BLOCKED, "candidate did not return a pytest failure"
                            )
                            break
                        if ci_failure:
                            candidate_log = f"Isolated pytest reported {failing} failed test(s)."
                if validation.passed and oracle:
                    # Separate process; oracle never enters model feedback or source context.
                    oracle_command = ("python", "-c", oracle)
                    if pilot:
                        code = "import sys\nsys.path.append('/work/src')\n" + oracle
                        oracle_command = ("python", "-I", "-B", "-c", code)
                    oracle_result = validate(workspace, candidate, (oracle_command,))
                    entry["oracle"] = asdict(oracle_result)
                    if not oracle_result.passed:
                        run.transition(RepairState.REJECTED, "withheld behavioral oracle failed")
                        break
                if validation.passed:
                    reason = (
                        "isolated verification and oracle passed" if oracle
                        else "isolated verification passed"
                    )
                    run.transition(RepairState.VERIFIED, reason)
                elif replaying:
                    run.transition(RepairState.TRIAGED, "isolated validation still fails")
                    run.transition(RepairState.EXHAUSTED, "saved candidate did not verify")
                else:
                    if investigator:
                        investigator.record_red_execution(candidate.patch)
                    feedback = (
                        "Previous proposed patch:\n"
                        + candidate.patch
                        + "\nActual isolated verification:\n"
                        + (candidate_log if ci_failure else validation.stdout + validation.stderr)
                        + retry_guidance
                    )[-16_000:]
                    run.transition(RepairState.TRIAGED, "isolated validation still fails")
    except RepairBudgetExceeded as error:
        report["error"] = str(error)
    except (ModelError, PatchRejected, ValueError, OSError, RuntimeError) as error:
        report["error"] = f"{type(error).__name__}: {error}"
        if isinstance(error, ModelError):
            report["malformed_model_response"] = error.raw_response
            report["failed_model_request"] = error.request_json
        if not run.is_terminal:
            target = (
                RepairState.REJECTED if isinstance(error, PatchRejected) else RepairState.BLOCKED
            )
            run.transition(target, str(error) or type(error).__name__)
    report["original_preserved"] = hashes(read_snapshot(repository)) == report["original_sha256"]
    if not report["original_preserved"]:
        raise RuntimeError("original repository changed during evaluation")
    report["outcome"] = run.state.value
    report["counters"] = {
        "attempts": run.attempts_used,
        "model_calls": run.model_calls_used,
        "tool_calls": run.tool_calls_used,
    }
    report["history"] = [asdict(item) for item in run.history]
    report["duration_seconds"] = time.monotonic() - started
    if investigator:
        report["investigation"] = {
            "events": investigator.events, "native": investigator.native,
            "model_requests": investigator.model_requests,
        }
    return report
