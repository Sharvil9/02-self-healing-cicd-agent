"""Discovery boundary tests with synthetic GitHub workflow runs."""

from __future__ import annotations

from unittest.mock import Mock, call

import pytest

from self_healing_ci.github_discovery import DiscoveredFailure, discover_failures
from self_healing_ci.github_gateway import GitHubProfile
from self_healing_ci.github_http import API_ORIGIN, GitHubError, GitHubHTTP, _Response

REPOSITORY = {"id": 19, "full_name": "example/project", "fork": False}
WORKFLOW_ID = 57
WORKFLOW_PATH = ".github/workflows/ci.yml"
SHA = "a" * 40
PROFILE = GitHubProfile("example/project", 19, WORKFLOW_PATH, "b" * 64, "pytest", "Run pytest")
REPO_PATH = "/repos/example/project"
RUNS_PATH = f"{REPO_PATH}/actions/workflows/{WORKFLOW_ID}/runs"
QUERY = "?event=push&status=failure&per_page=20"


def run(run_id=109, **fields):
    return {
        "id": run_id, "run_attempt": 2, "head_sha": SHA, "workflow_id": WORKFLOW_ID,
        "head_branch": "main", "path": WORKFLOW_PATH, "event": "push", "status": "completed",
        "conclusion": "failure", "repository": REPOSITORY, "head_repository": REPOSITORY,
        **fields,
    }


def stub(runs, *, total=None, repository=REPOSITORY):
    http = Mock(spec=GitHubHTTP)
    http.get_json.side_effect = [repository, {
        "total_count": len(runs) if total is None else total, "workflow_runs": runs,
    }]
    return http


def test_returns_first_page_only_and_preserves_run_identity_and_order():
    unnamed_path = run(55)
    del unnamed_path["path"]
    candidates = [
        run(56, head_branch="feature/issue", path=f"{WORKFLOW_PATH}@refs/heads/feature/issue"),
        unnamed_path,
        run(54, path=f"{WORKFLOW_PATH}@main"),
        *[run(number) for number in range(53, 36, -1)],
    ]
    http = stub(candidates, total=26)

    assert discover_failures(http, PROFILE, WORKFLOW_ID) == tuple(
        DiscoveredFailure(number, 2, SHA) for number in range(56, 36, -1)
    )
    assert http.mock_calls == [call.get_json(REPO_PATH), call.get_json(RUNS_PATH + QUERY)]


def test_empty_page_has_no_candidates():
    assert discover_failures(stub([]), PROFILE, WORKFLOW_ID) == ()


def test_filters_agent_branch_and_other_branches_before_queueing():
    candidates = [
        run(51, head_branch="codex/repair-42-aaaaaaaaaaaa"),
        run(52, head_branch="approved"),
        run(53, head_branch="unapproved"),
    ]
    assert discover_failures(
        stub(candidates), PROFILE, WORKFLOW_ID, base_branch="approved",
    ) == (DiscoveredFailure(52, 2, SHA),)
    found = discover_failures(stub(candidates), PROFILE, WORKFLOW_ID)
    assert tuple(item.run_id for item in found) == (52, 53)

@pytest.mark.parametrize("workflow_id", [0, True, "57", 2**63])
def test_invalid_workflow_id_cannot_reach_the_network(workflow_id):
    http = stub([])
    with pytest.raises(GitHubError, match="numeric workflow ID"):
        discover_failures(http, PROFILE, workflow_id)
    http.get_json.assert_not_called()


@pytest.mark.parametrize("fields", [
    {"id": 0}, {"id": 2**63}, {"head_sha": "a" * 39}, {"run_attempt": True},
    {"workflow_id": str(WORKFLOW_ID)}, {"workflow_id": WORKFLOW_ID + 1},
    {"event": "pull_request"}, {"status": "in_progress"}, {"conclusion": "cancelled"},
    {"path": None}, {"path": ".github/workflows/different.yml"},
    {"path": f"{WORKFLOW_PATH}@other"},
    {"head_branch": "../main", "path": f"{WORKFLOW_PATH}@../main"},
    {"repository": {**REPOSITORY, "id": 20}},
    {"head_repository": {**REPOSITORY, "fork": True}},
    {"head_repository": {**REPOSITORY, "full_name": "Example/project"}},
    {"head_repository": None},
])
def test_discovery_does_not_accept_a_page_containing_an_untrusted_run(fields):
    http = stub([run(201), run(202, **fields)])
    with pytest.raises(GitHubError, match="profile|response object|SHA"):
        discover_failures(http, PROFILE, WORKFLOW_ID)


def test_duplicate_run_id_with_changed_identity_is_rejected():
    http = stub([run(89), run(89, run_attempt=3, head_sha="c" * 40)])
    with pytest.raises(GitHubError, match="duplicate workflow run ID"):
        discover_failures(http, PROFILE, WORKFLOW_ID)


@pytest.mark.parametrize("total, runs", [
    (-1, []), (False, []), (1, []), (21, [run(n) for n in range(1, 22)]), (0, {}),
])
def test_inconsistent_or_oversized_page_is_rejected(total, runs):
    with pytest.raises(GitHubError, match="invalid workflow runs page"):
        discover_failures(stub(runs, total=total), PROFILE, WORKFLOW_ID)


def test_wrong_repository_stops_before_listing():
    http = stub([], repository={**REPOSITORY, "fork": True})
    with pytest.raises(GitHubError, match="repository identity"):
        discover_failures(http, PROFILE, WORKFLOW_ID)
    http.get_json.assert_called_once_with(REPO_PATH)


def test_transport_allows_only_the_fixed_workflow_discovery_get(monkeypatch):
    http = GitHubHTTP()
    request = Mock(return_value=_Response(200, b'{}'))
    monkeypatch.setattr(http, "_request", request)
    monkeypatch.setattr(http, "_authorization", Mock(return_value="synthetic-read-token"))

    assert http.get_json(RUNS_PATH + QUERY) == {}
    request.assert_called_once_with(
        "GET", API_ORIGIN + RUNS_PATH + QUERY, token="synthetic-read-token",
    )
    for path in (
        RUNS_PATH,
        RUNS_PATH + QUERY.replace("status=failure", "status=success"),
        RUNS_PATH + QUERY.replace("per_page=20", "per_page=100"),
        RUNS_PATH + QUERY + "&page=2",
        RUNS_PATH.replace(str(WORKFLOW_ID), "ci.yml") + QUERY,
    ):
        with pytest.raises(GitHubError, match="Unsupported GitHub read endpoint"):
            http.get_json(path)
    assert request.call_count == 1
