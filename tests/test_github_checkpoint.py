"""Check the private checkpoint boundary without GitHub calls or inference."""

import hashlib
import json
import os
import stat
from dataclasses import replace

import pytest

from self_healing_ci.candidate_workspace import WorkspacePolicy
from self_healing_ci.contracts import PatchCandidate
from self_healing_ci.github_checkpoint import (
    check_checkpoint_destination,
    load_checkpoint,
    load_workspace_checkpoint,
    save_checkpoint,
    save_workspace_checkpoint,
)
from self_healing_ci.github_http import GitHubError
from self_healing_ci.llama_model import K2_MODEL

PROVENANCE = {
    "repository": "example/sample", "repository_id": 17,
    "run_id": 81, "run_attempt": 1, "job_id": 29,
    "workflow_path": ".github/workflows/ci.yml", "workflow_sha256": "a" * 64,
    "head_sha": "1" * 40, "head_branch": "main", "tree_sha": "2" * 40,
}
VALIDATION = {
    "passed": True, "exit_code": 0, "timed_out": False, "output_limited": False,
    "image_id": "sha256:" + "a" * 64, "cleanup_confirmed": True, "pytest_passed_count": 3,
}
EDIT = PatchCandidate(
    "--- a/src/sample.py\n"
    "+++ b/src/sample.py\n"
    "@@ -1,2 +1,2 @@\n"
    " def message():\n"
    "-    return 'ready'\n"
    "+    return 'démarré'\n",
    ("src/sample.py",), "private explanation canary", K2_MODEL,
)
CANDIDATE_SHA = "0" * 64
SECOND_PATH = "src/z.py"
BODY_EDIT = replace(
    EDIT,
    patch=(
        EDIT.patch
        + "--- a/src/z.py\n"
        "+++ b/src/z.py\n"
        "@@ -1,2 +1,3 @@\n"
        " def value():\n"
        "-    return 1\n"
        "+    result = 2\n"
        "+    return result\n"
    ),
    changed_paths=(*EDIT.changed_paths, SECOND_PATH),
)
BODY_SCOPE = {EDIT.changed_paths[0]: frozenset({"message"}), SECOND_PATH: frozenset({"value"})}
BODY_DIGESTS = {EDIT.changed_paths[0]: CANDIDATE_SHA, SECOND_PATH: "1" * 64}
ORACLE_SHA = "a" * 64


@pytest.fixture
def path(tmp_path):
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    return private / "repair.json"


def test_checkpoint_preserves_exact_utf8_patch_and_projects_metadata(path):
    check_checkpoint_destination(path)
    save_checkpoint(
        path, {**PROVENANCE, "job_log": "secret log canary"}, EDIT, CANDIDATE_SHA,
        {**VALIDATION, "stdout": "sensitive stdout canary"},
    )
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    saved = load_checkpoint(path, PROVENANCE)
    assert saved.candidate.patch.encode("utf-8") == EDIT.patch.encode("utf-8")
    assert saved.candidate.changed_paths == EDIT.changed_paths
    assert saved.candidate.producer == K2_MODEL
    assert saved.patch_sha256 == hashlib.sha256(EDIT.patch.encode("utf-8")).hexdigest()
    assert saved.candidate_sha256 == CANDIDATE_SHA
    data = json.loads(path.read_bytes())
    assert data["validation"] == VALIDATION
    assert data["provenance"] == PROVENANCE
    assert b"canary" not in path.read_bytes()
    assert sorted(item.name for item in path.parent.iterdir()) == [path.name]


def test_checkpoint_cannot_overwrite_existing_bytes(path):
    path.write_bytes(b"existing content")
    for action in (
        lambda: check_checkpoint_destination(path),
        lambda: save_checkpoint(path, PROVENANCE, EDIT, CANDIDATE_SHA, VALIDATION),
    ):
        with pytest.raises(GitHubError, match="already exists"):
            action()
    assert path.read_bytes() == b"existing content"


def test_provenance_and_patch_bytes_must_match(path):
    save_checkpoint(path, PROVENANCE, EDIT, CANDIDATE_SHA, VALIDATION)
    with pytest.raises(GitHubError, match="does not match"):
        load_checkpoint(path, {**PROVENANCE, "run_attempt": 2})
    data = json.loads(path.read_bytes())
    data["patch"] = data["patch"].replace("démarré", "revised")
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(GitHubError, match="patch digest"):
        load_checkpoint(path, PROVENANCE)


def test_stale_or_unconfirmed_validation_cannot_be_saved(path):
    with pytest.raises(GitHubError, match="validation evidence"):
        save_checkpoint(
            path, PROVENANCE, EDIT, CANDIDATE_SHA, {**VALIDATION, "cleanup_confirmed": False},
        )
    assert not path.exists()


def test_io_failure_keeps_partial_bytes_out_of_the_checkpoint(path, monkeypatch):
    def failed_sync(_descriptor):
        raise OSError("injected file sync failure")

    monkeypatch.setattr("self_healing_ci.github_checkpoint.os.fsync", failed_sync)
    with pytest.raises(GitHubError, match="cannot store"):
        save_checkpoint(path, PROVENANCE, EDIT, CANDIDATE_SHA, VALIDATION)
    assert not list(path.parent.iterdir())


@pytest.mark.parametrize("unsafe_path", ["symlink", "readable", "oversized", "fifo"])
def test_unsafe_input_file_is_rejected(path, unsafe_path):
    save_checkpoint(path, PROVENANCE, EDIT, CANDIDATE_SHA, VALIDATION)
    if unsafe_path == "symlink":
        raw = path.with_name("actual.json")
        path.rename(raw)
        path.symlink_to(raw)
    elif unsafe_path == "readable":
        path.chmod(0o644)
    elif unsafe_path == "oversized":
        path.write_bytes(b"x" * 129_000)
    else:
        path.unlink()
        os.mkfifo(path, 0o600)
    with pytest.raises(GitHubError, match="checkpoint"):
        load_checkpoint(path, PROVENANCE)


def test_private_directory_cannot_be_inside_a_git_worktree_via_alias(path):
    checkout = path.parent / "checkout"
    internal = checkout / "ignored"
    internal.mkdir(parents=True, mode=0o700)
    (checkout / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    path.parent.joinpath("alias").symlink_to(internal, target_is_directory=True)
    with pytest.raises(GitHubError, match="outside a Git checkout"):
        check_checkpoint_destination(path.parent / "alias" / path.name)


def test_shared_parent_cannot_store_checkpoint(path):
    path.parent.chmod(0o750)
    with pytest.raises(GitHubError, match="owner-only"):
        check_checkpoint_destination(path)


def test_duplicate_fields_and_protected_source_are_rejected(path):
    save_checkpoint(path, PROVENANCE, EDIT, CANDIDATE_SHA, VALIDATION)
    path.write_bytes(b'{"schema": 1,' + path.read_bytes()[1:])
    with pytest.raises(GitHubError, match="invalid JSON"):
        load_checkpoint(path, PROVENANCE)
    with pytest.raises(GitHubError, match="canonical source diff"):
        save_checkpoint(
            path.with_name("invalid.json"), PROVENANCE,
            replace(EDIT, changed_paths=("tests/sample.py",)), CANDIDATE_SHA, VALIDATION,
        )


def test_body_checkpoint_binds_exact_scope_and_digests_for_all_files(path):
    save_checkpoint(
        path, PROVENANCE, BODY_EDIT, BODY_DIGESTS, VALIDATION, authorized_functions=BODY_SCOPE,
    )
    data = json.loads(path.read_bytes())
    assert data["schema"] == 2
    assert data["candidate_sha256"] == BODY_DIGESTS
    assert data["paths"] == list(BODY_EDIT.changed_paths)
    saved = load_checkpoint(path, PROVENANCE, authorized_functions=BODY_SCOPE)
    assert saved.candidate.patch.encode() == BODY_EDIT.patch.encode()
    assert saved.content_digests == BODY_DIGESTS
    assert saved.authorized_functions == BODY_SCOPE

    with pytest.raises(GitHubError, match="unsupported schema"):
        load_checkpoint(path, PROVENANCE)
    with pytest.raises(GitHubError, match="authorized function scope"):
        load_checkpoint(
            path, PROVENANCE,
            authorized_functions={**BODY_SCOPE, SECOND_PATH: frozenset({"another"})},
        )

    del data["candidate_sha256"][SECOND_PATH]
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(GitHubError, match="digest for each changed source file"):
        load_checkpoint(path, PROVENANCE, authorized_functions=BODY_SCOPE)


def test_body_checkpoint_rejects_changed_paths_outside_scope(path):
    with pytest.raises(GitHubError, match="canonical source diff in scope"):
        save_checkpoint(
            path, PROVENANCE, BODY_EDIT, BODY_DIGESTS, VALIDATION,
            authorized_functions={EDIT.changed_paths[0]: BODY_SCOPE[EDIT.changed_paths[0]]},
        )
    assert not path.exists()


def test_workspace_checkpoint_binds_original_scope_and_inventory(path):
    original = {"src/old.py": b"OLD = 1\n", "tests/test_sample.py": b"# protected\n"}
    files = {"src/new.py": "MESSAGE = 'démarré'\n".encode(),
             "src/empty.py": b"", "tests/test_sample.py": original["tests/test_sample.py"]}
    policy = WorkspacePolicy(allow_create=True, allow_delete=True)
    save_workspace_checkpoint(
        path, PROVENANCE, original, files, VALIDATION,
        workspace_policy=policy, oracle_sha256=ORACLE_SHA,
    )

    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    value = json.loads(path.read_bytes())
    assert value["schema"] == 3
    assert value["delta"] == {
        "src/new.py": "MESSAGE = 'démarré'\n", "src/empty.py": "", "src/old.py": None,
    }
    loaded = load_workspace_checkpoint(
        path, PROVENANCE, original, workspace_policy=policy, oracle_sha256=ORACLE_SHA,
    )
    assert loaded.files == files
    assert loaded.delta_sha256 == value["delta_sha256"]
    assert loaded.provenance == PROVENANCE
    assert loaded.oracle_sha256 == ORACLE_SHA
    with pytest.raises(GitHubError, match="approved run or scope"):
        load_workspace_checkpoint(
            path, PROVENANCE, original, workspace_policy=replace(policy, allow_create=False),
            oracle_sha256=ORACLE_SHA,
        )
    with pytest.raises(GitHubError, match="approved run or scope"):
        load_workspace_checkpoint(
            path, PROVENANCE, {**original, "src/old.py": b"OLD = 2\n"}, workspace_policy=policy,
            oracle_sha256=ORACLE_SHA,
        )
    with pytest.raises(GitHubError, match="approved run or scope"):
        load_workspace_checkpoint(
            path, PROVENANCE, original, workspace_policy=policy, oracle_sha256="b" * 64,
        )
    value["delta"]["src/new.py"] = "MESSAGE = 'modified'\n"
    path.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(GitHubError, match="digest differs"):
        load_workspace_checkpoint(
            path, PROVENANCE, original, workspace_policy=policy, oracle_sha256=ORACLE_SHA,
        )


def test_workspace_checkpoint_rejects_protected_test_edit(path):
    original = {"src/a.py": b"A = 1\n", "tests/test_sample.py": b"# protected\n"}
    with pytest.raises(GitHubError, match="workspace scope"):
        save_workspace_checkpoint(
            path, PROVENANCE, original, {**original, "tests/test_sample.py": b""},
            VALIDATION, workspace_policy=WorkspacePolicy(allow_create=True, allow_delete=True),
            oracle_sha256=ORACLE_SHA,
        )
    assert not path.exists()
