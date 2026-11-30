import hashlib

import pytest

from self_healing_ci.candidate_workspace import (
    CandidateWorkspace,
    WorkspacePolicy,
    workspace_delta,
    workspace_diff,
)


def _change(path, replacement, *, kind="replace", expected="1"):
    return {"path": path, "kind": kind, "expected": expected, "replacement": replacement}


def test_coordinated_edits_create_delete_and_revert_as_new_revisions():
    original = {
        "src/pkg/__init__.py": b"",
        "src/pkg/main.py": b"VALUE = 1\n",
        "src/pkg/pricing.py": b"def price():\n    return 1\n",
        "src/pkg/old.py": b"OLD = 1\n",
        "tests/test_price.py": b"def test_price():\n    assert True\n",
    }
    policy = WorkspacePolicy(roots=("src/pkg/",), allow_create=True, allow_delete=True)
    workspace = CandidateWorkspace(original, policy)
    new_source = "from .routes import Policy\n\nPOLICY = Policy()\n"
    changes = [
        _change("src/pkg/main.py", new_source, expected="VALUE = 1\n"),
        _change("src/pkg/pricing.py", "round(1.5)"),
        _change("src/pkg/routes.py", "class Policy:\n    pass\n", kind="create", expected=""),
        _change("src/pkg/old.py", "", kind="delete",
                expected=hashlib.sha256(original["src/pkg/old.py"]).hexdigest()),
    ]
    assert workspace.edit(0, changes) == 1
    candidate = workspace.snapshot()
    delta = workspace_delta(original, candidate, policy)
    assert workspace.changed_paths() == tuple(delta)
    assert len(delta) == 4 and delta["src/pkg/old.py"] is None
    assert candidate["src/pkg/main.py"] == new_source.encode()
    assert "+++ /dev/null" in workspace.diff("src/pkg/old.py")
    assert "--- /dev/null" in workspace.diff("src/pkg/routes.py")
    assert workspace.diff() == workspace_diff(original, candidate)
    assert "tests/" not in workspace.diff()
    candidate.clear()
    assert "src/pkg/routes.py" in workspace.snapshot()
    assert workspace.revert(1, 0) == 2 and workspace.snapshot() == original
    assert workspace.changed_paths() == ()
    assert workspace.revert(2, 1) == 3 and "src/pkg/routes.py" in workspace.snapshot()


def test_invalid_batch_and_stale_revisions_never_commit_partial_changes():
    original = {"src/main.py": b"VALUE = 1\n", "tests/test_main.py": b"VALUE = 1\n"}
    workspace = CandidateWorkspace(original, WorkspacePolicy())
    good = _change("src/main.py", "2")
    with pytest.raises(ValueError, match="outside the approved"):
        workspace.edit(0, [good, _change("tests/test_main.py", "2")])
    assert workspace.revision == 0 and workspace.snapshot() == original

    assert workspace.edit(0, [good]) == 1
    with pytest.raises(ValueError, match="stale"):
        workspace.edit(0, [good])
    with pytest.raises(ValueError, match="stale"):
        workspace.revert(0, 0)
    with pytest.raises(ValueError, match="unique fragment"):
        workspace.edit(1, [good])
    assert workspace.revision == 1 and workspace.snapshot()["src/main.py"] == b"VALUE = 2\n"


def test_overlapping_replace_targets_are_ambiguous():
    workspace = CandidateWorkspace({"src/main.py": b"TEXT = 'aaaa'\n"}, WorkspacePolicy())
    with pytest.raises(ValueError, match="unique fragment"):
        workspace.edit(0, [_change("src/main.py", "b", expected="aaa")])
    assert workspace.revision == 0


def test_replay_checks_creation_deletion_and_protection_independently():
    original = {"src/main.py": b"NAME = 1\n", "tests/test_case.py": b""}
    policy = WorkspacePolicy()
    with pytest.raises(ValueError, match="creation"):
        workspace_delta(original, {**original, "src/new.py": b""}, policy)
    with pytest.raises(ValueError, match="deletion"):
        workspace_delta(original, {"tests/test_case.py": b""}, policy)
    with pytest.raises(ValueError, match="outside the approved"):
        workspace_delta(original, {**original, "tests/test_case.py": b"DATA = 2\n"}, policy)


def test_workspace_rejects_turning_a_populated_directory_into_a_file():
    original = {"src/pkg.py/module.py": b""}
    policy = WorkspacePolicy(allow_create=True, allow_delete=True)
    with pytest.raises(ValueError, match="both a file and a directory"):
        workspace_delta(original, {"src/pkg.py": b""}, policy)


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("src/pkg/../../../host.py", "canonical"),
        ("src/pkg/conftest.py", "outside the approved"),
        ("src/typing.py", "outside the approved"),
        ("src/pkg/test_case.py", "outside the approved"),
        ("src/pkg/pyproject.toml", "outside the approved"),
        ("src/PKG/extra.py", "case folding"),
        ("src/pkg.py", "collides with a package"),
    ],
)
def test_dangerous_paths_fail_even_when_creation_is_enabled(path, message):
    workspace = CandidateWorkspace({"src/pkg/main.py": b""}, WorkspacePolicy(allow_create=True))
    with pytest.raises(ValueError, match=message):
        workspace.edit(0, [_change(path, "", kind="create", expected="")])
    assert workspace.revision == 0


def test_file_changed_batch_and_revision_limits_are_enforced():
    original = {"src/a.py": b"A = 1\n", "src/b.py": b"B = 1\n"}
    policy = WorkspacePolicy(
        max_changed=1, max_batch=2, max_revisions=1, max_file_bytes=12, max_total_bytes=15,
    )
    workspace = CandidateWorkspace(original, policy)
    a, b = _change("src/a.py", "2"), _change("src/b.py", "2")
    with pytest.raises(ValueError, match="batch size"):
        workspace.edit(0, [a, b, a])
    with pytest.raises(ValueError, match="changed-file"):
        workspace.edit(0, [a, b])
    with pytest.raises(ValueError, match="byte limit"):
        workspace.edit(0, [_change("src/a.py", "32767")])
    assert workspace.edit(0, [a]) == 1
    with pytest.raises(ValueError, match="revision budget"):
        workspace.revert(1, 0)


def test_invalid_text_and_known_credentials_never_enter_a_revision():
    workspace = CandidateWorkspace({"src/a.py": b"A = 1\n"}, WorkspacePolicy())
    with pytest.raises(ValueError, match="NUL-free LF"):
        workspace.edit(0, [_change("src/a.py", "\x00")])
    credential_marker = "'" + "ghp_" + "a" * 22 + "'"
    with pytest.raises(ValueError, match="possible credential") as error:
        workspace.edit(0, [_change("src/a.py", credential_marker)])
    assert credential_marker not in str(error.value)
    assert workspace.revision == 0
