"""Local GitHub publication transport checks with synthetic credentials and responses."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest

from self_healing_ci import github_http
from self_healing_ci.github_http import GitHubError, GitHubHTTP
from self_healing_ci.github_write_http import GitHubWriteHTTP

REPO = "example/project"
REPO_ID = 19
ORIGIN = f"https://api.github.com/repos/{REPO}"
BRANCH = "codex/repair-37-abcdefabcdef"
BASE = "main"
PARENT = "a" * 40
TREE = "b" * 40
HEAD = "c" * 40
TOKEN = "synthetic-write-installation-token"


def response(status, payload):
    return github_http._Response(status, json.dumps(payload).encode())


def ref_payload(branch, sha):
    return {"ref": f"refs/heads/{branch}", "object": {"type": "commit", "sha": sha}}


@pytest.fixture
def client():
    http = Mock(spec=GitHubHTTP)
    http._authorization.return_value = TOKEN
    return GitHubWriteHTTP(REPO, REPO_ID, http), http._request


def write_environment(monkeypatch, permissions):
    monkeypatch.setenv("GITHUB_APP_ID", "2")
    monkeypatch.setenv("GITHUB_APP_INSTALLATION_ID", "3")
    monkeypatch.setenv("GITHUB_APP_PRIVATE_KEY_PATH", "/mock.pem")
    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY_ID", str(REPO_ID))
    monkeypatch.setattr(github_http, "_app_jwt", Mock(return_value="synthetic-app-jwt"))
    request = Mock(return_value=response(201, {
        "permissions": permissions,
        "repositories": [{"id": REPO_ID}],
        "token": TOKEN,
        "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    }))
    monkeypatch.setattr(GitHubHTTP, "_request", request)
    return request


def test_mint_write_token_has_exact_repository_and_permissions(monkeypatch):
    permissions = {"contents": "write", "pull_requests": "write"}
    request = write_environment(monkeypatch, {**permissions, "metadata": "read"})

    GitHubWriteHTTP.from_environment(REPO, REPO_ID)

    request.assert_called_once()
    assert request.call_args.args == (
        "POST", "https://api.github.com/app/installations/3/access_tokens",
    )
    assert request.call_args.kwargs["token"] == "synthetic-app-jwt"
    assert json.loads(request.call_args.kwargs["body"]) == {
        "repository_ids": [REPO_ID], "permissions": permissions,
    }


@pytest.mark.parametrize("repository, repository_id", [
    ("different/project", REPO_ID), (REPO, REPO_ID + 1), ("example/..", REPO_ID),
])
def test_write_token_refuses_unapproved_targets_before_network(
    monkeypatch, repository, repository_id,
):
    request = write_environment(monkeypatch, {})
    monkeypatch.setenv("GH_TOKEN", "unrelated-synthetic-cli-token")

    with pytest.raises(GitHubError, match="authorized GitHub App publication scope"):
        GitHubWriteHTTP.from_environment(repository, repository_id)
    request.assert_not_called()
    github_http._app_jwt.assert_not_called()


@pytest.mark.parametrize("permissions", [
    {"actions": "read", "contents": "read"},
    {"contents": "write", "pull_requests": "write", "actions": "read"},
    {"contents": "write", "pull_requests": "write", "metadata": "write"},
])
def test_write_token_rejects_different_permission_scopes(monkeypatch, permissions):
    write_environment(monkeypatch, permissions)
    with pytest.raises(GitHubError, match="permissions"):
        GitHubWriteHTTP.from_environment(REPO, REPO_ID)


def test_reads_only_exact_repo_refs_and_objects(client):
    writer, request = client
    repo = {"id": REPO_ID, "full_name": REPO, "fork": False, "default_branch": BASE}
    request.side_effect = [
        response(200, repo), response(200, ref_payload(BASE, PARENT)), response(404, {}),
        response(200, {"sha": PARENT}), response(200, {"sha": TREE, "tree": []}),
        response(200, [{"number": 7}]),
    ]

    assert writer.repository() == repo
    assert writer.ref(BASE) == PARENT
    assert writer.ref(BRANCH) is None
    assert writer.commit(PARENT) == {"sha": PARENT}
    assert writer.tree(TREE) == {"sha": TREE, "tree": []}
    assert writer.find_pulls(BRANCH) == [{"number": 7}]

    for call, endpoint in zip(request.call_args_list[:5], (
        "", "/git/ref/heads/main", f"/git/ref/heads/{BRANCH}",
        f"/git/commits/{PARENT}", f"/git/trees/{TREE}?recursive=1",
    ), strict=True):
        assert call.args == ("GET", ORIGIN + endpoint)
        assert call.kwargs == {"token": TOKEN}
    method, url = request.call_args.args
    assert method == "GET"
    assert url.split("?", 1)[0] == ORIGIN + "/pulls"
    assert parse_qs(urlsplit(url).query) == {
        "state": ["all"], "head": [f"example:{BRANCH}"], "per_page": ["2"],
    }


def test_only_typed_mutations_send_bounded_payloads(client):
    writer, request = client
    request.side_effect = [
        response(201, {"sha": TREE}), response(201, {"sha": HEAD}),
        response(201, ref_payload(BRANCH, HEAD)), response(201, {"number": 7}),
    ]
    source = "def value():\n    return '修复'\n"
    assert writer.create_tree(PARENT, {"src/project/rule.py": source.encode()}) == TREE
    assert writer.create_commit(TREE, PARENT, "Repair failed pytest check") == HEAD
    writer.create_branch(BRANCH, HEAD)
    assert writer.create_pull(BRANCH, BASE, "Repair check", "Verified locally\n") == {"number": 7}

    expected = (
        ("/git/trees", {"base_tree": PARENT, "tree": [{
            "path": "src/project/rule.py", "mode": "100644", "type": "blob", "content": source,
        }]}),
        ("/git/commits", {
            "tree": TREE, "parents": [PARENT], "message": "Repair failed pytest check",
        }),
        ("/git/refs", {"ref": f"refs/heads/{BRANCH}", "sha": HEAD}),
        ("/pulls", {
            "head": BRANCH, "base": BASE, "title": "Repair check", "body": "Verified locally\n",
        }),
    )
    for call, (endpoint, payload) in zip(request.call_args_list, expected, strict=True):
        assert call.args == ("POST", ORIGIN + endpoint)
        assert call.kwargs["token"] == TOKEN
        assert call.kwargs["body"].isascii()
        assert json.loads(call.kwargs["body"]) == payload


@pytest.mark.parametrize("method, args", [
    ("ref", ("main?per_page=99",)),
    ("ref", ("release/../main",)),
    ("tree", ("main",)),
    ("create_branch", (BASE, HEAD)),
    ("create_branch", ("codex/repair-99-ABCDEFABCDEF", HEAD)),
    ("create_branch", (BRANCH, "main")),
    ("create_commit", (TREE, "main", "Repair check")),
    ("create_tree", (TREE, {".github/workflows/ci.yml": b"workflow\n"})),
    ("create_tree", (TREE, {"src/project/test_rule.py": b"test\n"})),
    ("create_tree", (TREE, {"src/project/rule.py": b"invalid source\r\n"})),
    ("create_tree", (TREE, {"src/project/rule.py": b"\xff\n"})),
    ("create_tree", (TREE, {"src/allowed.py": b"1\n", "tests/test_rule.py": b"2\n"})),
    ("create_tree", (TREE, {})),
    ("create_tree", (TREE, {f"src/file{index}.py": b"1\n" for index in range(4)})),
    ("create_pull", (BRANCH, BRANCH, "Repair", "Verified")),
    ("create_pull", (BRANCH, "codex/repair-elsewhere", "Repair", "Verified")),
    ("create_pull", (BRANCH, BASE, "Repair\ninvalid", "Verified")),
    ("create_pull", (BRANCH, BASE, "Repair", "x" * 8_193)),
])
def test_malformed_or_protected_operation_never_reaches_network(client, method, args):
    writer, request = client
    with pytest.raises(GitHubError):
        getattr(writer, method)(*args)
    request.assert_not_called()


def test_create_tree_sends_multiple_exact_blobs_in_one_request(client):
    writer, request = client
    request.return_value = response(201, {"sha": TREE})
    files = {"src/nested/z.py": "return 'démarré'\n".encode(), "src/a.py": b"x = 1\n"}

    assert writer.create_tree(PARENT, files) == TREE
    request.assert_called_once()
    assert json.loads(request.call_args.kwargs["body"]) == {
        "base_tree": PARENT,
        "tree": [
            {"path": path, "mode": "100644", "type": "blob", "content": files[path].decode()}
            for path in sorted(files)
        ],
    }


def test_workspace_tree_transmits_additions_and_exact_deletion_entries(client):
    writer, request = client
    request.return_value = response(201, {"sha": TREE})
    files = {
        "src/stale.py": None, "src/empty.py": b"", "src/a.py": b"class A: ...\n",
        "src/b.py": b"from a import A\n",
    }
    assert writer.create_tree(PARENT, files, workspace_limit=4) == TREE
    entries = {
        entry["path"]: entry for entry in json.loads(request.call_args.kwargs["body"])["tree"]
    }
    assert entries["src/stale.py"] == {
        "path": "src/stale.py", "mode": "100644", "type": "blob", "sha": None,
    }
    assert entries["src/empty.py"]["content"] == ""
    assert entries["src/b.py"]["content"] == "from a import A\n"


def test_workspace_tree_still_blocks_protected_files_and_limits(client):
    writer, request = client
    with pytest.raises(GitHubError):
        writer.create_tree(PARENT, {"tests/test_stale.py": None}, workspace_limit=20)
    with pytest.raises(GitHubError):
        writer.create_tree(PARENT, {"src/a.py": b"", "src/b.py": None}, workspace_limit=1)
    request.assert_not_called()


def test_unexpected_responses_fail_closed_and_keep_diagnostics_safe(client):
    writer, request = client
    request.side_effect = [
        response(200, {"id": REPO_ID + 1, "full_name": REPO, "fork": False}),
        response(200, ref_payload("other", HEAD)),
        response(201, ref_payload(BRANCH, PARENT)),
        response(200, [{}, {}, {}]),
        response(422, {"message": "synthetic-sensitive-body"}),
    ]
    with pytest.raises(GitHubError, match="repository identity"):
        writer.repository()
    with pytest.raises(GitHubError, match="requested branch"):
        writer.ref(BRANCH)
    with pytest.raises(GitHubError, match="requested commit"):
        writer.create_branch(BRANCH, HEAD)
    with pytest.raises(GitHubError, match="invalid page"):
        writer.find_pulls(BRANCH)
    with pytest.raises(GitHubError, match="HTTP status 422") as caught:
        writer.create_pull(BRANCH, BASE, "Repair check", "Verified")
    assert "synthetic-sensitive-body" not in str(caught.value)
