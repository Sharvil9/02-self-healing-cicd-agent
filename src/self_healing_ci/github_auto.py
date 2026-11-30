"""Process explicitly approved GitHub failures within a private local queue."""

from __future__ import annotations

import hashlib
import json
import os
import signal
import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

from .engineering_session import WorkspaceOptions
from .github_discovery import discover_failures
from .github_gateway import GitHubProfile, _positive_id
from .github_http import GitHubError, GitHubHTTP
from .github_intake import (
    _authorized_functions,
    _check_base_branch,
    _profile_from_environment,
    repair_github,
)
from .github_queue import WorkerJob, open_worker, record_failures
from .investigation import InvestigationLimits


@contextmanager
def _graceful_termination() -> Iterator[None]:
    def interrupted(_number, _frame):
        raise KeyboardInterrupt

    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = signal.signal(signal.SIGTERM, interrupted)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)


def _process(
    state: Path,
    profile: GitHubProfile,
    workflow_id: int,
    base_branch: str,
    job: WorkerJob,
    allow_functions: Sequence[str],
    investigation: InvestigationLimits | None,
    workspace: WorkspaceOptions | None,
) -> tuple[int, bool]:
    prefix = f"{state.name}-{job.run_id}-{job.run_attempt}"
    checkpoint = state.with_name(f"{prefix}.candidate.json")
    report = state.with_name(f"{prefix}.try-{job.attempts}.json")
    resume = os.path.lexists(checkpoint)
    if job.attempts > 1 and not resume:
        print("M05 cannot recover an interrupted job without a verified checkpoint.")
        return 2, False
    code = repair_github(
        profile.repository, job.run_id, workflow_path=profile.workflow_path,
        workflow_sha256=profile.workflow_sha256, job_name=profile.job_name,
        step_name=profile.step_name, output=report, expected_head=job.head_sha,
        expected_attempt=job.run_attempt, expected_run_head=job.head_sha,
        expected_workflow_id=workflow_id, base_branch=base_branch, allow_functions=allow_functions,
        save_candidate=None if resume else checkpoint,
        resume_candidate=checkpoint if resume else None,
        investigation=None if resume else investigation,
        workspace=workspace,
    )
    # A verified checkpoint can reconcile partial publication on the next invocation.
    deferred = code == 2 and not resume and os.path.lexists(checkpoint)
    return code, deferred


def auto_github(
    repository: str,
    workflow_id: int,
    *,
    workflow_path: str,
    workflow_sha256: str,
    job_name: str,
    step_name: str,
    base_branch: str,
    state: Path,
    scans: int,
    poll_seconds: int,
    max_jobs: int,
    allow_functions: Sequence[str],
    investigation: InvestigationLimits | None = None,
    workspace: WorkspaceOptions | None = None,
) -> int:
    """Discover, verify and publish at most the authorized number of jobs."""
    try:
        profile = _profile_from_environment(workflow_path, workflow_sha256, job_name, step_name)
        if repository != profile.repository or not _positive_id(workflow_id):
            raise GitHubError("repository or workflow is outside the approved worker profile")
        _check_base_branch(base_branch)
        if not (1 <= scans <= 60 and 5 <= poll_seconds <= 60 and 1 <= max_jobs <= 3):
            raise GitHubError("worker requires 1–60 scans, a 5–60 second interval, and 1–3 jobs")
        functions = _authorized_functions(allow_functions)
        if workspace is not None and (
            functions or investigation is not None or workspace.oracle_path is None
            or workspace.oracle_sha256 is None
        ):
            raise GitHubError("workspace worker requires one strategy and a private oracle")
        profile_values = [job_name, step_name, {
            path: sorted(names) for path, names in functions.items()
        }]
        if investigation is not None:
            profile_values.append(asdict(investigation))
        if workspace is not None:
            profile_values.append({
                "workspace": asdict(workspace.policy), "limits": asdict(workspace.limits),
                "oracle_sha256": workspace.oracle_sha256,
            })
        profile_data = json.dumps(profile_values, sort_keys=True).encode()
        profile_hash = hashlib.sha256(profile_data).hexdigest()
        processed = 0
        with (
            _graceful_termination(),
            open_worker(state, profile, workflow_id, base_branch, profile_hash) as worker,
        ):
            for index in range(scans):
                recovered = worker.claim(None)
                if recovered is not None and recovered.status == "terminal":
                    print(f"M05 recovery stopped. {recovered.result}.")
                    return 2
                jobs = [recovered] if recovered is not None else []
                if not jobs:
                    http = GitHubHTTP.from_environment(profile.repository_id)
                    found = discover_failures(http, profile, workflow_id, base_branch=base_branch)
                    record_failures(state, profile, workflow_id, found)
                    for evidence in sorted(found, key=lambda item: (item.run_id, item.run_attempt),
                                           reverse=True):
                        job = worker.claim(evidence)
                        if job is not None and job.status == "running":
                            jobs.append(job)
                            break
                if jobs:
                    job = jobs[0]
                    code, deferred = _process(
                        state, profile, workflow_id, base_branch, job, allow_functions,
                        investigation, workspace,
                    )
                    if code == 130:
                        return 130
                    if deferred:
                        print("M05 publication recovery is pending from the saved checkpoint.")
                        return 2
                    outcome = {0: "published", 1: "unverified", 2: "blocked"}[code]
                    worker.finish(job, outcome)
                    print(f"M05 job {job.run_id} attempt {job.run_attempt} {outcome}.")
                    processed += 1
                    if code or processed == max_jobs:
                        return code
                if index + 1 < scans:
                    time.sleep(poll_seconds)
    except GitHubError as error:
        print(f"M05 worker blocked. {error}")
        return 2
    except KeyboardInterrupt:
        return 130
    print(f"M05 worker finished {processed} job(s).")
    return 0
