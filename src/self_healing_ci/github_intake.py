"""Manual M03 repair entry point. Persist provenance and outcomes, not private text."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

from .github_gateway import GitHubActionsGateway, GitHubProfile
from .github_http import GitHubError, GitHubHTTP
from .ports import GitHubGateway
from .repair import repair_repository
from .state import RepairBudget
from .workspace import write_snapshot

_PROVENANCE_FIELDS = (
    "repository", "repository_id", "workflow_id", "workflow_path", "workflow_sha256",
    "run_id", "run_attempt", "run_event", "run_conclusion", "head_sha", "tree_sha",
    "job_id", "job_name", "step_number", "step_name", "job_log_bytes",
    "pytest_failed_count", "python_file_count", "python_source_bytes",
)


def _validation_summary(validation: dict) -> dict:
    metadata = validation.get("metadata", {})
    return {
        "passed": validation["passed"],
        "exit_code": validation["exit_code"],
        "duration_seconds": validation["duration_seconds"],
        "timed_out": validation["timed_out"],
        "output_limited": validation["output_limited"],
        "image_id": metadata.get("image_id"),
        "cleanup_confirmed": metadata.get("cleanup_confirmed", False),
    }


def _repair_summary(result: dict) -> dict:
    baseline = result.get("baseline")
    reproduced = result.get("ci_reproduced", False)
    error_kind = None
    if "failed_model_request" in result:
        error_kind = "model_response_or_transport"
    elif baseline is None:
        error_kind = "isolated_baseline"
    elif not reproduced:
        error_kind = "ci_failure_not_reproduced"
    elif result.get("model") is None and result["outcome"] == "blocked":
        error_kind = "model_unselected"
    elif result["outcome"] == "blocked":
        error_kind = "repair_or_validator"
    return {
        "outcome": result["outcome"],
        "failure_stage": error_kind,
        "snapshot_preserved": result["original_preserved"],
        "ci_reproduced": reproduced,
        "local_pytest_failed_count": result.get("ci_baseline_failed_count"),
        "local_pytest_baseline_test_count": result.get("ci_baseline_test_count"),
        "counters": result["counters"],
        "duration_seconds": result["duration_seconds"],
        "baseline": _validation_summary(baseline) if baseline is not None else None,
        "attempts": [
            {
                "policy_admitted": True,
                "patch_sha256": hashlib.sha256(entry["candidate"]["patch"].encode()).hexdigest(),
                "changed_file_count": len(entry["candidate"]["changed_paths"]),
                "validation": _validation_summary(entry["validation"]),
            }
            for entry in result["attempts"]
        ],
        "policy_rejections": len(result["rejected_proposals"]),
        "model_refused": any(response["refusal"] is not None for response in result["inference"]),
        "model_responses": [
            {"duration_seconds": response["duration_seconds"]}
            for response in result["inference"]
        ],
        "states": [transition["to_state"] for transition in result["history"]],
    }


def _profile_from_environment(
    workflow_path: str, workflow_sha256: str, job_name: str, step_name: str
) -> GitHubProfile:
    name = os.environ.get("GITHUB_APP_ALLOWED_REPOSITORY", "")
    numeric_id = os.environ.get("GITHUB_APP_ALLOWED_REPOSITORY_ID", "")
    if not name or not numeric_id.isascii() or not numeric_id.isdecimal() or len(numeric_id) > 19:
        raise GitHubError(
            "set GITHUB_APP_ALLOWED_REPOSITORY and GITHUB_APP_ALLOWED_REPOSITORY_ID locally"
        )
    return GitHubProfile(name, int(numeric_id), workflow_path, workflow_sha256, job_name, step_name)


def _run(repository: str, run_id: int, profile: GitHubProfile, result: dict) -> None:
    # Validate operator authorization before the controller contacts GitHub or Ollama.
    if repository != profile.repository or not 0 < run_id < 2**63:
        raise GitHubError("repository or run is outside the authorized intake profile")
    gateway: GitHubGateway = GitHubActionsGateway(
        GitHubHTTP.from_environment(profile.repository_id), profile
    )
    failure = gateway.retrieve_workflow_failure(repository, run_id)
    result["github"] = {key: failure.metadata[key] for key in _PROVENANCE_FIELDS}
    result["stage"] = "repair"
    with tempfile.TemporaryDirectory(prefix="self-healing-ci-github-") as temporary:
        snapshot = Path(temporary) / "source"
        write_snapshot(failure.files, snapshot)
        repair = repair_repository(
            snapshot,
            None,
            budget=RepairBudget(2, 2, 8),
            ci_failure=failure.evidence,
            expected_failed_count=failure.metadata["pytest_failed_count"],
        )
    result.update(_repair_summary(repair))


def repair_github(
    repository: str,
    run_id: int,
    *,
    workflow_path: str,
    workflow_sha256: str,
    job_name: str,
    step_name: str,
    output: Path,
) -> int:
    """Retrieve one failure and reproduce it locally while model selection is open."""
    try:
        fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError:
        print("M03 blocked. Choose a new writable report path.")
        return 2
    with os.fdopen(fd, "w", encoding="utf-8") as report:
        result = {
            "schema": 1, "stage": "github_intake", "outcome": "blocked", "model": None,
        }
        try:
            profile = _profile_from_environment(workflow_path, workflow_sha256, job_name, step_name)
            _run(repository, run_id, profile, result)
        except GitHubError as error:
            # Transport and gateway exceptions are fixed diagnostics without response content.
            result["reason"] = str(error)
        except (OSError, RuntimeError, ValueError):
            result["reason"] = "isolated repair or snapshot could not complete"
        json.dump(result, report, indent=2)
        report.write("\n")
    print(f"M03 {result['stage']} outcome: {result['outcome']}.")
    if "reason" in result:
        print(result["reason"])
        return 2
    return 0 if result["outcome"] == "verified" else 1
