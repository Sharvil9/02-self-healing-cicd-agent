"""Bounded read-only discovery and durable queuing for one approved workflow."""

from __future__ import annotations

import json
import time
from pathlib import Path

from .github_discovery import discover_failures
from .github_gateway import _positive_id
from .github_http import GitHubError, GitHubHTTP
from .github_intake import _profile_from_environment
from .github_queue import record_failures


def watch_github(
    repository: str,
    workflow_id: int,
    *,
    workflow_path: str,
    workflow_sha256: str,
    state: Path,
    scans: int,
    poll_seconds: int,
) -> int:
    """Discover failures without starting repair or modifying the remote."""
    try:
        profile = _profile_from_environment(workflow_path, workflow_sha256, "pytest", "Run pytest")
        if repository != profile.repository or not _positive_id(workflow_id):
            raise GitHubError("repository or workflow is outside the approved discovery profile")
        if type(scans) is not int or type(poll_seconds) is not int or not (
            1 <= scans <= 60 and 5 <= poll_seconds <= 60
        ):
            raise GitHubError("watch requires 1 to 60 scans and a 5 to 60 second interval")
        for index in range(scans):
            http = GitHubHTTP.from_environment(profile.repository_id)
            failures = discover_failures(http, profile, workflow_id)
            fresh, pending = record_failures(state, profile, workflow_id, failures)
            print(json.dumps({
                "scan": index + 1,
                "repo_id": profile.repository_id,
                "workflow_id": workflow_id,
                "new_failures": fresh,
                "pending_failures": pending,
            }), flush=True)
            if index + 1 < scans:
                time.sleep(poll_seconds)
    except GitHubError as error:
        print(f"M05 discovery blocked. {error}")
        return 2
    except KeyboardInterrupt:
        return 130
    return 0
