"""One bounded local repair cycle; every code execution goes to the validator."""

from __future__ import annotations

import hashlib
import json
import tempfile
import time
from dataclasses import asdict, replace
from pathlib import Path

from .ci_logs import pytest_failure_count, pytest_failure_counts, pytest_pass_count
from .contracts import FailureEvidence, PatchCandidate
from .isolation import SandboxSpec, ValidationRequest
from .model import ModelError
from .patches import PatchRejected, apply_repair_candidate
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
) -> dict:
    """Return evidence; never write to the original repository or retry transport failures."""
    if ci_failure is not None and (
        ci_failure.workflow_run_id is None
        or type(expected_failed_count) is not int
        or expected_failed_count <= 0
    ):
        raise ValueError("GitHub repair requires a verified run and ordinary pytest failure count")
    started = time.monotonic()
    run = RepairRun(
        ci_failure.delivery_id if ci_failure else "local-evaluation", budget or RepairBudget()
    )
    report: dict = {
        "schema": 1,
        "model": model.model,
        "attempts": [],
        "inference": [],
        "rejected_proposals": [],
    }
    original = read_snapshot(repository)
    report["original_sha256"] = hashes(original)
    snapshot_digest = hashlib.sha256(
        json.dumps(report["original_sha256"], sort_keys=True).encode()
    ).hexdigest()
    revision = ci_failure.commit_sha if ci_failure else snapshot_digest
    commands = (CI_PYTEST if ci_failure else PYTEST,)
    sentinel = PatchCandidate("baseline (no patch)", (), "capture failure", "controller")
    spec = spec or SandboxSpec(
        wall_timeout_seconds=20,
        cpu_timeout_seconds=10,
        memory_limit_mb=256,
        max_output_bytes=32_768,
    )

    def validate(snapshot, candidate, selected_commands):
        run.consume_tool_call()
        return validator_factory(snapshot, image=image).validate(
            ValidationRequest(revision, candidate, selected_commands, spec)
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
            if ci_failure:
                counts = pytest_failure_counts(local_log)
                local_failures = None if counts is None else counts[0]
                baseline_test_count = None if counts is None else sum(counts)
                reproduced = counts is not None and local_failures == expected_failed_count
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
                run.transition(RepairState.BLOCKED, "isolated baseline did not reproduce CI")
            else:
                run.transition(RepairState.TRIAGED, "isolated baseline failure captured")
            feedback = ""
            # Raw target files are data only. Exclude README solution clues and oracle.
            sources = {
                name: data.decode("utf-8")
                for name, data in original.items()
                if name.endswith(".py") and name.startswith(("src/", "tests/"))
            }
            if ci_failure:
                evidence = replace(
                    ci_failure,
                    log_excerpt=ci_failure.log_excerpt
                    + f"\nIsolated pytest reported {expected_failed_count} failed test(s).",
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
            while not run.is_terminal:
                if run.attempts_used >= run.budget.max_attempts:
                    run.transition(RepairState.EXHAUSTED, "repair attempt budget exhausted")
                    break
                run.consume_model_call()
                response = model.repair(evidence, sources, feedback=feedback)
                report["inference"].append(asdict(response))
                if response.refusal is not None:
                    run.transition(RepairState.REJECTED, response.refusal)
                    break
                candidate = response.candidate
                if candidate is None:
                    raise ValueError("model returned neither candidate nor refusal")
                run.consume_tool_call()
                workspace = root / f"attempt-{run.model_calls_used}"
                write_snapshot(original, workspace)
                try:
                    apply_repair_candidate(workspace, candidate)
                except PatchRejected as error:
                    report["rejected_proposals"].append(
                        {
                            "candidate": asdict(candidate),
                            "reason": str(error),
                        }
                    )
                    feedback = (
                        "Previous proposed patch was rejected before execution: "
                        + str(error)
                        + RETRY_GUIDANCE
                    )[-16_000:]
                    continue
                after = hashes(read_snapshot(workspace))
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
                if ci_failure:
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
                        candidate_log = f"Isolated pytest reported {failing} failed test(s)."
                if validation.passed and oracle:
                    # Separate process; oracle never enters model feedback or source context.
                    oracle_result = validate(workspace, candidate, (("python", "-c", oracle),))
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
                else:
                    feedback = (
                        "Previous proposed patch:\n"
                        + candidate.patch
                        + "\nActual isolated verification:\n"
                        + (candidate_log if ci_failure else validation.stdout + validation.stderr)
                        + RETRY_GUIDANCE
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
    return report
