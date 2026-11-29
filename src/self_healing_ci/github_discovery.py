"""Read one bounded page of candidate GitHub Actions failures for M05."""

from __future__ import annotations

from dataclasses import dataclass

from .github_gateway import (
    _BRANCH,
    GitHubProfile,
    _matches,
    _object,
    _positive_id,
    _same_id,
    _sha,
)
from .github_http import GitHubError, GitHubHTTP

_PAGE_SIZE = 20


@dataclass(frozen=True, slots=True)
class DiscoveredFailure:
    """A candidate that still requires immutable intake and workflow review."""

    run_id: int
    run_attempt: int
    head_sha: str


def _same_repository(value: object, profile: GitHubProfile) -> bool:
    repository = _object(value)
    return (
        _same_id(repository.get("id"), profile.repository_id)
        and repository.get("full_name") == profile.repository
        and repository.get("fork") is False
    )


def _matches_workflow_path(run: dict, path: str) -> bool:
    if "path" not in run or run["path"] == path:
        return True
    branch = run.get("head_branch")
    return (
        _matches(branch, _BRANCH)
        and all(part not in {"", ".", ".."} for part in branch.split("/"))
        and run["path"] in (f"{path}@{branch}", f"{path}@refs/heads/{branch}")
    )


def discover_failures(
    http: GitHubHTTP, profile: GitHubProfile, workflow_id: int,
    *, base_branch: str | None = None,
) -> tuple[DiscoveredFailure, ...]:
    """List a first page from the authorized workflow using the read-only App scope."""
    if not _positive_id(workflow_id):
        raise GitHubError("discovery requires a positive numeric workflow ID")

    repository = f"/repos/{profile.repository}"
    if not _same_repository(http.get_json(repository), profile):
        raise GitHubError("GitHub repository identity does not match discovery authorization")
    response = http.get_json(
        f"{repository}/actions/workflows/{workflow_id}/runs"
        f"?event=push&status=failure&per_page={_PAGE_SIZE}"
    )
    total, runs = response.get("total_count"), response.get("workflow_runs")
    if (
        type(total) is not int or total < 0 or not isinstance(runs, list)
        or len(runs) != min(total, _PAGE_SIZE)
    ):
        raise GitHubError("GitHub discovery returned an invalid workflow runs page")

    discovered: list[DiscoveredFailure] = []
    seen_run_ids: set[int] = set()
    for value in runs:
        run = _object(value)
        run_id, attempt = run.get("id"), run.get("run_attempt")
        if (
            not _positive_id(run_id) or not _positive_id(attempt)
            or not _same_id(run.get("workflow_id"), workflow_id)
            or run.get("event") != "push" or run.get("status") != "completed"
            or run.get("conclusion") != "failure"
            or not _same_repository(run.get("repository"), profile)
            or not _same_repository(run.get("head_repository"), profile)
            or not _matches_workflow_path(run, profile.workflow_path)
        ):
            raise GitHubError("GitHub discovery returned a run outside the approved profile")
        if run_id in seen_run_ids:
            raise GitHubError("GitHub discovery returned a duplicate workflow run ID")
        seen_run_ids.add(run_id)
        head_sha = _sha(run.get("head_sha"))
        branch = run.get("head_branch")
        if isinstance(branch, str) and branch.lower().startswith("codex/repair-"):
            continue
        if base_branch is None or branch == base_branch:
            discovered.append(DiscoveredFailure(run_id, attempt, head_sha))
    return tuple(discovered)
