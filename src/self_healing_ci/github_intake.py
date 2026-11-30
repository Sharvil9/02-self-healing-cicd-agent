"""Manual M03 repair entry point. Persist provenance and outcomes, not private text."""

from __future__ import annotations

import hashlib
import json
import keyword
import os
import tempfile
import time
from collections.abc import Sequence
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path

from .ci_logs import pytest_pass_count
from .engineering_session import WorkspaceOptions, baseline_counts, run_engineering, verified_tests
from .github_gateway import GitHubActionsGateway, GitHubFailure, GitHubProfile, _positive_id, _sha
from .github_http import GitHubError, GitHubHTTP
from .investigation import InvestigationLimits, Investigator
from .isolation import ValidationResult
from .k2_runtime import DEFAULT_MODEL_FILE, DEFAULT_SERVER, K2_CONTEXT, K2RepairSession
from .llama_model import K2_MODEL
from .patches import PatchRejected, _validate_source_path
from .policy import PatchSafetyPolicy
from .ports import GitHubGateway
from .repair import repair_repository
from .state import RepairBudget
from .workspace import hashes, write_snapshot

_PROVENANCE_FIELDS = (
    "repository", "repository_id", "workflow_id", "workflow_path", "workflow_sha256",
    "run_id", "run_attempt", "run_event", "run_conclusion", "head_sha", "head_branch", "tree_sha",
    "job_id", "job_name", "step_number", "step_name", "job_log_bytes",
    "pytest_failed_count", "python_file_count", "python_source_bytes",
)
_CHECKPOINT_FIELDS = (
    "repository", "repository_id", "workflow_id", "workflow_path", "workflow_sha256",
    "run_id", "run_attempt", "run_event", "run_conclusion", "head_sha", "head_branch", "tree_sha",
    "job_id", "job_name", "step_number", "step_name", "pytest_failed_count",
)
VALIDATOR_IMAGE = "sha256:dbbd75b2f6343c65c759a3be758b478a4b5dd71cf84a44f2ba60d32e84dd5f62"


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
        "pytest_passed_count": pytest_pass_count(
            validation["stdout"] + "\n" + validation["stderr"]
        ) if validation["passed"] else None,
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


def _authorized_functions(values: Sequence[str]) -> dict[str, frozenset[str]]:
    paths: dict[str, set[str]] = {}
    for value in values:
        path, _, name = value.partition(":")
        if len(path) > 220 or not name.isidentifier() or keyword.iskeyword(name):
            raise GitHubError("function scope requires a source path and top-level Python name")
        try:
            _validate_source_path(path)
        except PatchRejected:
            raise GitHubError("function scope requires an eligible Python source path") from None
        paths.setdefault(path, set()).add(name)
    if len(paths) > PatchSafetyPolicy().max_changed_files:
        raise GitHubError("function scope exceeds the maximum number of source files")
    return {path: frozenset(names) for path, names in paths.items()}


def _check_base_branch(branch: str) -> None:
    from .github_write_http import _check_branch

    _check_branch(branch)
    if branch.lower().startswith("codex/repair-"):
        raise GitHubError("agent-generated repair branches are outside publication scope")


def _run_workspace(
    profile: GitHubProfile, failure: GitHubFailure, provenance: dict, result: dict,
    workspace: WorkspaceOptions, server: Path, artifact: Path, expected_head: str | None,
    save: Path | None, resume: Path | None, base_branch: str | None,
) -> None:
    from .github_checkpoint import load_workspace_checkpoint, save_workspace_checkpoint
    from .github_publish import eligible_workspace, publish_workspace
    from .github_write_http import GitHubWriteHTTP
    from .workspace_runner import engineering_oracle, engineering_verifier

    validate = engineering_verifier(failure.evidence.commit_sha)
    independent = None
    oracle_sha256 = workspace.oracle_sha256
    if workspace.oracle_path is not None:
        independent, actual_oracle = engineering_oracle(
            failure.evidence.commit_sha, workspace.oracle_path,
        )
        if actual_oracle != oracle_sha256:
            raise GitHubError("workspace oracle differs from the approved profile")
    result.update(stage="repair", scope="revisioned_workspace")
    runtime = None
    saved = None
    if resume is not None:
        if independent is None or oracle_sha256 is None:
            raise GitHubError("workspace checkpoint replay requires its approved oracle")
        saved = load_workspace_checkpoint(
            resume, provenance, failure.files,
            workspace_policy=workspace.policy, oracle_sha256=oracle_sha256,
        )
        deadline = time.monotonic() + workspace.limits.seconds
        baseline = validate(failure.files, None, deadline - time.monotonic())
        total = sum(baseline_counts(baseline, failure.metadata["pytest_failed_count"]))
        validation = validate(saved.files, None, deadline - time.monotonic())
        result.update(
            candidate_source="workspace_checkpoint", model=None, model_requests=0,
            baseline=_validation_summary(asdict(baseline)),
            validation=_validation_summary(asdict(validation)),
        )
        if not verified_tests(validation, total):
            return
        oracle = independent(saved.files, deadline - time.monotonic())
        if not oracle.passed:
            result["outcome"] = "independent_check_failed"
            return
        final = saved.files
        verified_sha256 = hashes(final)
    else:
        with ExitStack() as resources:
            session = K2RepairSession(resources, server, artifact, 4096, workspace_profile=True)
            runtime = result["model_runtime"] = session.metadata
            report, final = run_engineering(
                failure.files, session, workspace.policy, validate, verify_independent=independent,
                limits=workspace.limits,
                expected_failed_count=failure.metadata["pytest_failed_count"],
            )
        result.update(
            outcome=report["outcome"], revision=report["revision"],
            model_requests=report["model_requests"], executions=report["executions"],
            changed_file_count=len(report["changed_paths"]),
            baseline=_validation_summary(report["baseline"]) if report["baseline"] else None,
            validation=_validation_summary(report["validation"]) if report["validation"] else None,
            workspace_actions=[
                {"action": event["action"], "revision": event.get("after_revision")}
                for turn in report["trace"] for event in turn["events"]
            ],
        )
        if final is None:
            return
        baseline = ValidationResult(**report["baseline"])
        validation = ValidationResult(**report["validation"])
        oracle = ValidationResult(**report["independent"]) if report["independent"] else None
        verified_sha256 = report["verified_sha256"]
    result.update(outcome="verified", independent_verified=bool(oracle and oracle.passed))
    if expected_head is None:
        return
    if oracle is None or oracle_sha256 is None:
        raise GitHubError("workspace publication requires a verified independent oracle")
    result["stage"] = "github_publication"
    if save is not None:
        eligible_workspace(
            profile, failure, final, baseline, validation, runtime, expected_head,
            workspace_policy=workspace.policy, verified_sha256=verified_sha256,
            independent=oracle, oracle_sha256=oracle_sha256,
        )
        save_workspace_checkpoint(
            save, provenance, failure.files, final, result["validation"],
            workspace_policy=workspace.policy, oracle_sha256=oracle_sha256,
        )
        result["candidate_saved"] = True
    publish_workspace(
        lambda: GitHubWriteHTTP.from_environment(profile.repository, profile.repository_id),
        profile, failure, final, baseline, validation, runtime, expected_head,
        result["publication"],
        workspace_policy=workspace.policy, base_branch=base_branch, checkpoint=saved,
        verified_sha256=verified_sha256, independent=oracle, oracle_sha256=oracle_sha256,
    )


def _run(
    repository: str, run_id: int, profile: GitHubProfile, result: dict,
    server: Path, artifact: Path, context: int, expected_head: str | None,
    save_candidate: Path | None, resume_candidate: Path | None,
    functions: dict[str, frozenset[str]], queued_identity: tuple[int, str] | None,
    base_branch: str | None, workflow_id: int | None,
    investigation: InvestigationLimits | None,
    workspace: WorkspaceOptions | None,
) -> None:
    # Validate operator authorization before the controller contacts GitHub or starts K2.
    if repository != profile.repository or not 0 < run_id < 2**63:
        raise GitHubError("repository or run is outside the authorized intake profile")
    from . import github_checkpoint

    if save_candidate is not None:
        github_checkpoint.check_checkpoint_destination(save_candidate)
    reader = GitHubHTTP.from_environment(profile.repository_id)
    gateway: GitHubGateway = GitHubActionsGateway(reader, profile)
    failure = gateway.retrieve_workflow_failure(repository, run_id)
    result["github"] = {key: failure.metadata[key] for key in _PROVENANCE_FIELDS}
    if expected_head is not None and failure.evidence.commit_sha != expected_head:
        raise GitHubError("failed commit does not match the approved publication head")
    if queued_identity is not None and queued_identity != (
        failure.metadata["run_attempt"], failure.evidence.commit_sha,
    ):
        raise GitHubError("failed run head or attempt differs from the approved queued selection")
    if workflow_id is not None and failure.metadata["workflow_id"] != workflow_id:
        raise GitHubError("failed run workflow differs from the approved queued selection")
    if base_branch is not None:
        from .github_write_http import GitHubWriteHTTP

        if (
            failure.metadata["head_branch"] != base_branch
            or GitHubWriteHTTP(repository, profile.repository_id, reader).ref(base_branch)
            != expected_head
        ):
            raise GitHubError("approved base branch is stale or differs from the failed run")
    provenance = {key: failure.metadata[key] for key in _CHECKPOINT_FIELDS}
    if workspace is not None:
        _run_workspace(
            profile, failure, provenance, result, workspace, server, artifact, expected_head,
            save_candidate, resume_candidate, base_branch,
        )
        return
    saved = None
    if resume_candidate is not None:
        saved = github_checkpoint.load_checkpoint(
            resume_candidate, provenance, authorized_functions=functions or None,
        )
        result.update(candidate_source="checkpoint", model=None)
    result["stage"] = "repair"
    runtime = None
    with ExitStack() as resources:
        model = None
        if saved is None:
            session = K2RepairSession(
                resources, server, artifact, context, function_body=bool(functions),
            )
            runtime = result["model_runtime"] = session.metadata
            model = session
            if investigation is not None:
                def history(path):
                    if model.deadline - time.monotonic() < 16:
                        return {"available": False, "reason": "history deadline"}
                    http = GitHubHTTP.from_environment(profile.repository_id)
                    http._deadline = min(http._deadline, model.deadline)
                    try:
                        gateway = GitHubActionsGateway(http, profile)
                        return gateway.investigation_history(failure, path)
                    except GitHubError:
                        return {"available": False}

                model = Investigator(session, investigation, history=history)
        temporary = resources.enter_context(
            tempfile.TemporaryDirectory(prefix="self-healing-ci-github-")
        )
        snapshot = Path(temporary) / "source"
        write_snapshot(failure.files, snapshot)
        options = {
            "image": VALIDATOR_IMAGE,
            "budget": RepairBudget(3, 3, 14) if investigation else RepairBudget(2, 2, 8),
            "ci_failure": failure.evidence,
            "expected_failed_count": failure.metadata["pytest_failed_count"],
        }
        if saved is not None:
            options["saved_candidate"] = saved.candidate
        if functions:
            options["authorized_functions"] = functions
            result["scope"] = "authorized_function_bodies"
        repair = repair_repository(snapshot, model, **options)
    result.update(_repair_summary(repair))
    if "investigation" in repair:
        result["investigation"] = [
            {"action": event.get("action"), "elapsed_seconds": event["elapsed_seconds"]}
            for event in repair["investigation"]["events"]
        ]
    if expected_head is not None and result["outcome"] == "verified":
        from .contracts import PatchCandidate
        from .github_publish import eligible_candidate, publish_verified
        from .github_write_http import GitHubWriteHTTP

        result["stage"] = "github_publication"
        if save_candidate is not None:
            edit = eligible_candidate(
                profile, failure, repair, runtime, expected_head,
                authorized_functions=functions or None,
            )
            attempt = repair["attempts"][-1]
            github_checkpoint.save_checkpoint(
                save_candidate, provenance, PatchCandidate(**attempt["candidate"]),
                {path: hashlib.sha256(data).hexdigest() for path, data in edit.after_files.items()},
                result["attempts"][-1]["validation"],
                authorized_functions=functions or None,
            )
            result["candidate_saved"] = True
        publish_verified(
            lambda: GitHubWriteHTTP.from_environment(repository, profile.repository_id),
            profile, failure, repair, runtime, expected_head, result["publication"],
            checkpoint=saved, authorized_functions=functions or None, base_branch=base_branch,
        )


def repair_github(
    repository: str,
    run_id: int,
    *,
    workflow_path: str,
    workflow_sha256: str,
    job_name: str,
    step_name: str,
    output: Path,
    server: Path = DEFAULT_SERVER,
    artifact: Path = DEFAULT_MODEL_FILE,
    context: int = K2_CONTEXT,
    expected_head: str | None = None,
    save_candidate: Path | None = None,
    resume_candidate: Path | None = None,
    allow_functions: Sequence[str] = (),
    expected_attempt: int | None = None,
    expected_run_head: str | None = None,
    base_branch: str | None = None,
    expected_workflow_id: int | None = None,
    investigation: InvestigationLimits | None = None,
    workspace: WorkspaceOptions | None = None,
) -> int:
    """Repair one CI failure and publish only on explicit commit-bound opt-in."""
    milestone = "M04" if expected_head is not None else "M05" if allow_functions else "M03"
    try:
        fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError:
        print(f"{milestone} blocked. Choose a new writable report path.")
        return 2
    with os.fdopen(fd, "w", encoding="utf-8") as report:
        result = {
            "schema": 1, "stage": "github_intake", "outcome": "blocked", "model": K2_MODEL,
        }
        if expected_head is not None:
            result["publication"] = {"status": "blocked"}
        try:
            profile = _profile_from_environment(workflow_path, workflow_sha256, job_name, step_name)
            if expected_head is not None:
                _sha(expected_head)
            if base_branch is not None:
                _check_base_branch(base_branch)
                if expected_head is None:
                    raise GitHubError("an explicit base branch requires publication authorization")
            if (
                ((save_candidate or resume_candidate) and expected_head is None)
                or (save_candidate is not None and resume_candidate is not None)
            ):
                raise GitHubError("a single candidate checkpoint requires explicit publication")
            if investigation is not None and resume_candidate is not None:
                raise GitHubError("saved candidate replay runs without investigation")
            if workspace is not None:
                if allow_functions or investigation is not None:
                    raise GitHubError("select one repair strategy for the workspace")
                if expected_head is not None and (
                    workspace.oracle_path is None or workspace.oracle_sha256 is None
                ):
                    raise GitHubError("workspace publication requires a private oracle")
            queued_identity = None
            if expected_attempt is not None or expected_run_head is not None:
                if not _positive_id(expected_attempt):
                    raise GitHubError("queued run selection requires a positive run attempt")
                queued_identity = (expected_attempt, _sha(expected_run_head))
            if expected_workflow_id is not None and (
                not _positive_id(expected_workflow_id) or queued_identity is None
            ):
                raise GitHubError("workflow ID requires an exact queued run selection")
            _run(
                repository, run_id, profile, result, server, artifact, context, expected_head,
                save_candidate, resume_candidate, _authorized_functions(allow_functions),
                queued_identity, base_branch, expected_workflow_id, investigation, workspace,
            )
        except GitHubError as error:
            # Transport and gateway exceptions are fixed diagnostics without response content.
            result["reason"] = str(error)
        except (OSError, RuntimeError, ValueError):
            result["reason"] = "isolated repair or snapshot could not complete"
        json.dump(result, report, indent=2)
        report.write("\n")
    print(f"{milestone} {result['stage']} outcome: {result['outcome']}.")
    if expected_head is not None:
        print(f"Pull request publication {result['publication']['status']}.")
    if result["outcome"] == "interrupted":
        return 130
    if "reason" in result:
        print(result["reason"])
        return 2
    if expected_head is not None and result["outcome"] == "verified":
        return 0 if result["publication"]["status"] == "published" else 2
    return 0 if result["outcome"] == "verified" else 1
