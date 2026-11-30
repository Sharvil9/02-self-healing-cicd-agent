"""Publish a reviewable pull request from a verified, in-process GitHub repair."""

from __future__ import annotations

import hashlib
import tempfile
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from .ci_logs import pytest_failure_counts, pytest_pass_count
from .contracts import PatchCandidate
from .github_checkpoint import (
    SavedCheckpoint,
    SavedWorkspaceCheckpoint,
    _provenance,
    _workspace_handoff,
)
from .github_gateway import (
    _SHA256,
    MAX_TREE_ENTRIES,
    GitHubFailure,
    GitHubProfile,
    _matches,
    _object,
    _positive_id,
    _same_id,
    _sha,
)
from .github_http import GitHubError
from .github_intake import VALIDATOR_IMAGE
from .github_write_http import _check_base_branch
from .isolation import ValidationResult
from .k2_runtime import K2_CONTEXTS, K2_SHA256, LLAMA_BUILD
from .llama_model import K2_MODEL
from .patches import apply_pilot_candidate, apply_repair_candidate
from .policy import PatchSafetyPolicy
from .workspace import hashes, read_snapshot, write_snapshot

if TYPE_CHECKING:
    from .candidate_workspace import WorkspacePolicy


class PublicationHTTP(Protocol):
    """Operations on a single authorized repository."""

    def repository(self) -> dict: ...
    def ref(self, branch: str) -> str | None: ...
    def commit(self, sha: str) -> dict: ...
    def tree(self, sha: str) -> dict: ...
    def create_tree(
        self, base_tree: str, files: Mapping[str, bytes | None], *,
        workspace_limit: int | None = None,
    ) -> str: ...
    def create_commit(self, tree: str, parent: str, message: str) -> str: ...
    def create_branch(self, branch: str, sha: str) -> None: ...
    def find_pulls(self, branch: str) -> list[dict]: ...
    def create_pull(self, branch: str, base: str, title: str, body: str) -> dict: ...


@dataclass(frozen=True, slots=True)
class _VerifiedEdit:
    before_files: dict[str, bytes] = field(repr=False)
    after_files: dict[str, bytes] = field(repr=False)
    patch_sha256: str
    failed: int
    passed: int


def _verified_log(validation: dict, *, exit_code: int) -> str:
    metadata = _object(validation.get("metadata"))
    if (
        type(validation.get("exit_code")) is not int
        or validation["exit_code"] != exit_code
        or validation.get("passed") is not (exit_code == 0)
        or validation.get("timed_out") is not False
        or validation.get("output_limited") is not False
        or metadata.get("backend") != "docker"
        or metadata.get("image_id") != VALIDATOR_IMAGE
        or metadata.get("cleanup_confirmed") is not True
    ):
        raise GitHubError("repair lacks clean validation in the pinned sandbox")
    return validation["stdout"] + "\n" + validation["stderr"]


def _require_failed_run(profile: GitHubProfile, failure: GitHubFailure, expected_head: str) -> None:
    source = failure.metadata
    head = _sha(expected_head)
    run_id = source.get("run_id")
    if (
        source.get("repository") != profile.repository
        or not _same_id(source.get("repository_id"), profile.repository_id)
        or source.get("workflow_path") != profile.workflow_path
        or source.get("workflow_sha256") != profile.workflow_sha256
        or source.get("run_event") != "push"
        or source.get("run_conclusion") != "failure"
        or not _positive_id(run_id)
        or not _positive_id(source.get("run_attempt"))
        or not _positive_id(source.get("job_id"))
        or source.get("head_sha") != head
        or failure.evidence.commit_sha != head
        or failure.evidence.repository != profile.repository
        or failure.evidence.workflow_run_id != run_id
    ):
        raise GitHubError("repair is outside the authorized failed run and workflow")


def _require_model_runtime(model_runtime: dict | None) -> None:
    if (
        model_runtime is None
        or model_runtime.get("artifact_sha256") != K2_SHA256
        or model_runtime.get("runtime_build") != LLAMA_BUILD
        or model_runtime.get("context_tokens") not in K2_CONTEXTS
        or model_runtime.get("reaped") is not True
        or model_runtime.get("interruption") is not None
    ):
        raise GitHubError("repair lacks a verified K2 session")


def eligible_candidate(
    profile: GitHubProfile,
    failure: GitHubFailure,
    repair: dict,
    model_runtime: dict | None,
    expected_head: str,
    *,
    checkpoint: SavedCheckpoint | None = None,
    authorized_functions: Mapping[str, frozenset[str]] | None = None,
) -> _VerifiedEdit:
    """Recover only the exact bytes validated by the trusted repair controller."""
    _require_failed_run(profile, failure, expected_head)
    source = failure.metadata
    if (
        repair.get("outcome") != "verified"
        or repair.get("original_preserved") is not True
        or repair.get("ci_reproduced") is not True
        or repair.get("original_sha256") != hashes(failure.files)
        or not repair.get("attempts")
    ):
        raise GitHubError("repair is ineligible for publication")
    if checkpoint is None:
        if repair.get("model") != K2_MODEL:
            raise GitHubError("repair lacks a verified K2 session")
        _require_model_runtime(model_runtime)
    elif (
        model_runtime is not None
        or repair.get("model") is not None
        or repair.get("candidate_source") != "checkpoint"
        or repair.get("inference") != []
        or repair.get("counters", {}).get("model_calls") != 0
    ):
        raise GitHubError("repair lacks fresh isolated checkpoint verification")

    try:
        baseline = pytest_failure_counts(_verified_log(repair["baseline"], exit_code=1))
        attempt = repair["attempts"][-1]
        passed = pytest_pass_count(_verified_log(attempt["validation"], exit_code=0))
        if (
            baseline is None
            or not _positive_id(source.get("pytest_failed_count"))
            or baseline[0] != source["pytest_failed_count"]
            or baseline[0] != repair.get("ci_baseline_failed_count")
            or passed != sum(baseline)
            or passed != repair.get("ci_baseline_test_count")
        ):
            raise GitHubError("repair does not corroborate the complete baseline test count")
        record = attempt["candidate"]
        candidate = PatchCandidate(**record)
        limit = 1 if authorized_functions is None else PatchSafetyPolicy().max_changed_files
        if candidate.producer != K2_MODEL or not 1 <= len(candidate.changed_paths) <= limit:
            raise GitHubError("verified candidate exceeds the authorized source scope")
        patch_digest = hashlib.sha256(candidate.patch.encode()).hexdigest()
        if checkpoint is None:
            if not any(response.get("candidate") == record for response in repair["inference"]):
                raise GitHubError("verified repair has no matching K2 proposal")
        elif (
            candidate != checkpoint.candidate
            or patch_digest != checkpoint.patch_sha256
            or authorized_functions != checkpoint.authorized_functions
        ):
            raise GitHubError("revalidated patch differs from the checkpoint")
        before = {path: failure.files[path] for path in candidate.changed_paths}
        with tempfile.TemporaryDirectory(prefix="self-healing-ci-publication-") as temporary:
            snapshot = Path(temporary) / "source"
            write_snapshot(failure.files, snapshot)
            if authorized_functions is None:
                apply_repair_candidate(snapshot, candidate)
            else:
                apply_pilot_candidate(snapshot, candidate, authorized_functions)
            reconstructed = read_snapshot(snapshot)
        after = {path: reconstructed[path] for path in candidate.changed_paths}
        if (
            any(after[path] == original for path, original in before.items())
            or hashes(reconstructed) != attempt["candidate_sha256"]
            or reconstructed != {**failure.files, **after}
            or (checkpoint is not None and hashes(after) != checkpoint.content_digests)
        ):
            raise GitHubError("reconstructed candidate differs from verified candidate")
    except (KeyError, TypeError, ValueError, OSError):
        raise GitHubError("could not reconstruct the verified candidate") from None
    return _VerifiedEdit(
        before, after, patch_digest, baseline[0], passed,
    )


def _git_blob(content: bytes) -> str:
    return hashlib.sha1(f"blob {len(content)}\0".encode("ascii") + content).hexdigest()


def _tree_entries(http: PublicationHTTP, sha: str) -> dict[str, tuple[str, str, str]]:
    response = http.tree(sha)
    entries = response.get("tree")
    if (
        response.get("sha") != sha
        or response.get("truncated") is not False
        or not isinstance(entries, list)
        or len(entries) > MAX_TREE_ENTRIES
    ):
        raise GitHubError("publication tree is incomplete or exceeds intake limits")
    result = {}
    for raw in entries:
        entry = _object(raw)
        path, mode, kind = entry.get("path"), entry.get("mode"), entry.get("type")
        if not isinstance(path, str) or path in result or not all(
            isinstance(value, str) for value in (mode, kind)
        ):
            raise GitHubError("publication tree has invalid or duplicate entries")
        result[path] = (mode, kind, _sha(entry.get("sha")))
    return result


def _require_tree_change(
    before: dict[str, tuple[str, str, str]],
    after: dict[str, tuple[str, str, str]],
    edit: _VerifiedEdit,
) -> None:
    ancestors = set()
    for path in edit.before_files:
        parts = path.split("/")
        ancestors.update("/".join(parts[:index]) for index in range(1, len(parts)))
    expected_changes = ancestors | edit.before_files.keys()
    if (
        before.keys() != after.keys()
        or any(before.get(path) != ("100644", "blob", _git_blob(content))
               for path, content in edit.before_files.items())
        or any(after.get(path) != ("100644", "blob", _git_blob(content))
               for path, content in edit.after_files.items())
        or {path for path in before if before[path] != after[path]} != expected_changes
        or any(before[path][:2] != ("040000", "tree") or after[path][:2] != before[path][:2]
               for path in ancestors)
    ):
        raise GitHubError("proposed Git tree differs outside the verified source edit")


def _workspace_ancestors(edit: _VerifiedEdit) -> set[str]:
    affected = set()
    for path in edit.before_files.keys() | edit.after_files.keys():
        parts = path.split("/")
        affected.update("/".join(parts[:index]) for index in range(1, len(parts)))
    return affected


def _require_workspace_base(before: dict[str, tuple[str, str, str]], edit: _VerifiedEdit) -> None:
    if (
        any(before.get(path) != ("100644", "blob", _git_blob(content))
            for path, content in edit.before_files.items())
        or any(path in before for path in edit.after_files.keys() - edit.before_files.keys())
        or any(path in before and before[path][:2] != ("040000", "tree")
               for path in _workspace_ancestors(edit))
    ):
        raise GitHubError("workspace paths conflict with the immutable Git tree")


def _require_workspace_tree_change(
    before: dict[str, tuple[str, str, str]],
    after: dict[str, tuple[str, str, str]],
    edit: _VerifiedEdit,
) -> None:
    affected = _workspace_ancestors(edit)
    protected_trees = {
        path: value for path, value in before.items() if value[1] == "tree" and path not in affected
    }
    expected_leaves = {
        path: value for path, value in before.items()
        if value[1] != "tree" and path not in edit.before_files
    }
    expected_leaves.update({
        path: ("100644", "blob", _git_blob(content)) for path, content in edit.after_files.items()
    })
    required = {
        directory for directory in affected
        if any(path.startswith(directory + "/") for path in expected_leaves.keys()
               | protected_trees.keys())
    }
    if (
        {path: value for path, value in after.items() if value[1] != "tree"} != expected_leaves
        or {path: value for path, value in after.items()
            if value[1] == "tree" and path not in affected} != protected_trees
        or affected.intersection(after) != required
        or any(after[path][:2] != ("040000", "tree") or after[path] == before.get(path)
               for path in required)
    ):
        raise GitHubError("proposed Git tree differs outside the verified workspace changes")


def _commit_tree(http: PublicationHTTP, sha: str) -> tuple[dict, str]:
    commit = http.commit(sha)
    if commit.get("sha") != sha:
        raise GitHubError("publication commit identity did not match")
    return commit, _sha(_object(commit.get("tree")).get("sha"))


def _require_fresh_base(http: PublicationHTTP, branch: str, head: str) -> None:
    if http.ref(branch) != head:
        raise GitHubError("repository base moved away from the authorized failed commit")


def _require_fresh_branch(http: PublicationHTTP, branch: str, commit: str) -> None:
    if http.ref(branch) != commit:
        raise GitHubError("repair branch moved away from the verified commit")


def _require_repair_commit(
    commit: dict, tree: str, head: str, expected_tree: str, message: str
) -> None:
    parents = commit.get("parents")
    if (
        tree != expected_tree
        or not isinstance(parents, list)
        or len(parents) != 1
        or _object(parents[0]).get("sha") != head
        or commit.get("message") not in (message, message + "\n")
    ):
        raise GitHubError("repair branch has a conflicting commit")


def _evidence_body(
    failure: GitHubFailure, edit: _VerifiedEdit, *, function_body: bool, workspace: bool,
) -> str:
    source = failure.metadata
    url = f"https://github.com/{source['repository']}/actions/runs/{source['run_id']}"
    scope = "The patch policy admitted one existing Python return expression. "
    if workspace:
        count = len(edit.before_files.keys() | edit.after_files.keys())
        scope = (
            f"The workspace policy admitted source changes in {count} file(s). "
            "The approved independent correctness check passed. "
        )
    elif function_body:
        count = len(edit.after_files)
        count_label = "1 file." if count == 1 else f"{count} files."
        scope = (
            f"The patch policy admitted authorized Python function-body edits in {count_label} "
        )
    return (
        "## Isolated repair evidence\n\n"
        f"- [Failed GitHub Actions run]({url}), attempt {source['run_attempt']}, "
        f"job {source['job_id']}\n"
        f"- Reviewed workflow SHA-256 `{source['workflow_sha256']}`\n"
        f"- Failed commit `{source['head_sha']}` and tree `{source['tree_sha']}`\n"
        f"- Local baseline: {edit.failed} failed, {edit.passed - edit.failed} passed\n"
        f"- Candidate: {edit.passed} passed under the same isolated pytest command\n"
        f"- Pinned validator image `{VALIDATOR_IMAGE}`, cleanup confirmed\n"
        f"- Model `{K2_MODEL}`, llama.cpp build {LLAMA_BUILD}, "
        f"candidate patch SHA-256 `{edit.patch_sha256}`\n\n"
        f"{scope}"
        "GitHub and isolated pytest failure counts agreed. "
        "The isolated environment covers the approved Python test profile. "
        "Review the diff before taking further action.\n"
    )


def _matching_pull(
    matches: list[dict], profile: GitHubProfile, branch: str, base: str,
    head: str, commit: str, title: str, body: str,
) -> int | None:
    if not matches:
        return None
    if len(matches) != 1:
        raise GitHubError("multiple pull requests match the repair branch")
    pull = _object(matches[0])
    if (
        pull.get("state") != "open"
        or not _positive_id(pull.get("number"))
        or pull.get("title") != title
        or pull.get("body") != body
    ):
        raise GitHubError("existing pull request is closed or conflicts with the verified repair")
    for role, ref, sha in (("head", branch, commit), ("base", base, head)):
        endpoint = _object(pull.get(role))
        repo = _object(endpoint.get("repo"))
        if (
            endpoint.get("ref") != ref or endpoint.get("sha") != sha
            or not _same_id(repo.get("id"), profile.repository_id)
            or repo.get("full_name") != profile.repository
        ):
            raise GitHubError("pull request head or base does not match the authorized repair")
    return pull["number"]


def publish_verified(
    open_http: Callable[[], PublicationHTTP],
    profile: GitHubProfile,
    failure: GitHubFailure,
    repair: dict,
    model_runtime: dict | None,
    expected_head: str,
    publication: dict,
    *,
    checkpoint: SavedCheckpoint | None = None,
    authorized_functions: Mapping[str, frozenset[str]] | None = None,
    base_branch: str | None = None,
) -> None:
    """Create one immutable repair branch and pull request, or reconcile an exact match."""
    publication.update(status="blocked", mutation_requests=0)
    edit = eligible_candidate(
        profile, failure, repair, model_runtime, expected_head, checkpoint=checkpoint,
        authorized_functions=authorized_functions,
    )
    _publish_edit(
        open_http, profile, failure, expected_head, publication, edit,
        function_body=authorized_functions is not None, base_branch=base_branch,
    )


def eligible_workspace(
    profile: GitHubProfile, failure: GitHubFailure,
    files: dict[str, bytes], baseline: ValidationResult, validation: ValidationResult,
    model_runtime: dict | None, expected_head: str, *,
    workspace_policy: WorkspacePolicy, verified_sha256: Mapping[str, str],
    independent: ValidationResult, oracle_sha256: str,
    checkpoint: SavedWorkspaceCheckpoint | None = None,
) -> _VerifiedEdit:
    """Require the same protected verification before checkpointing or publishing."""
    _require_failed_run(profile, failure, expected_head)
    delta, digest = _workspace_handoff(failure.files, files, workspace_policy)
    if hashes(files) != verified_sha256:
        raise GitHubError("workspace bytes differ from the verified revision")
    if checkpoint is None:
        _require_model_runtime(model_runtime)
    elif (
        model_runtime is not None or checkpoint.files != files
        or digest != checkpoint.delta_sha256 or checkpoint.policy != workspace_policy
        or checkpoint.provenance != _provenance(failure.metadata)
        or checkpoint.oracle_sha256 != oracle_sha256
    ):
        raise GitHubError("workspace checkpoint differs from the verified revision or scope")
    counts = pytest_failure_counts(_verified_log(asdict(baseline), exit_code=1))
    passed = pytest_pass_count(_verified_log(asdict(validation), exit_code=0))
    expected = failure.metadata.get("pytest_failed_count")
    if (
        counts is None or not _positive_id(expected)
        or counts[0] != expected or passed != sum(counts)
    ):
        raise GitHubError("workspace does not corroborate the complete failed-run test count")
    _verified_log(asdict(independent), exit_code=0)
    if (
        not _matches(oracle_sha256, _SHA256)
        or independent.metadata.get("independent_match") is not True
        or independent.metadata.get("oracle_sha256") != oracle_sha256
    ):
        raise GitHubError("workspace lacks an approved independent correctness result")
    return _VerifiedEdit(
        {path: failure.files[path] for path in delta if path in failure.files},
        {path: content for path, content in delta.items() if content is not None},
        digest, counts[0], passed,
    )


def publish_workspace(
    open_http: Callable[[], PublicationHTTP], profile: GitHubProfile, failure: GitHubFailure,
    files: dict[str, bytes], baseline: ValidationResult, validation: ValidationResult,
    model_runtime: dict | None, expected_head: str, publication: dict, *,
    workspace_policy: WorkspacePolicy, verified_sha256: Mapping[str, str],
    independent: ValidationResult, oracle_sha256: str,
    base_branch: str | None = None, checkpoint: SavedWorkspaceCheckpoint | None = None,
) -> None:
    """Publish exact workspace bytes verified by an in-process protected test run."""
    publication.update(status="blocked", mutation_requests=0)
    edit = eligible_workspace(
        profile, failure, files, baseline, validation, model_runtime, expected_head,
        workspace_policy=workspace_policy, verified_sha256=verified_sha256,
        independent=independent, oracle_sha256=oracle_sha256, checkpoint=checkpoint,
    )
    _publish_edit(
        open_http, profile, failure, expected_head, publication, edit,
        function_body=False, base_branch=base_branch, workspace_limit=workspace_policy.max_changed,
    )


def _publish_edit(
    open_http: Callable[[], PublicationHTTP], profile: GitHubProfile, failure: GitHubFailure,
    expected_head: str, publication: dict, edit: _VerifiedEdit, *,
    function_body: bool, base_branch: str | None, workspace_limit: int | None = None,
) -> None:
    source = failure.metadata
    branch = f"codex/repair-{source['run_id']}-{expected_head[:12]}"
    base = source.get("head_branch")
    _check_base_branch(base)
    if base_branch is not None and base != base_branch:
        raise GitHubError("workflow run is outside the authorized publication base")
    base_tree = _sha(source.get("tree_sha"))
    title = f"Repair failed CI run {source['run_id']}"
    workspace = workspace_limit is not None
    body = _evidence_body(failure, edit, function_body=function_body, workspace=workspace)
    message = f"{title}\n\nVerified patch SHA-256: {edit.patch_sha256}"
    publication.update(branch=branch, expected_head=expected_head, patch_sha256=edit.patch_sha256)

    http = open_http()
    repository = http.repository()
    if (
        not _same_id(repository.get("id"), profile.repository_id)
        or repository.get("full_name") != profile.repository
        or repository.get("fork") is not False
        or (base_branch is None and repository.get("default_branch") != base)
    ):
        raise GitHubError("publication repository or default branch differs from the failed run")
    _require_fresh_base(http, base, expected_head)
    _, tree = _commit_tree(http, expected_head)
    if tree != base_tree:
        raise GitHubError("failed commit tree differs from the immutable intake")
    before = _tree_entries(http, base_tree)
    if workspace:
        _require_workspace_base(before, edit)
    require_tree_change = _require_workspace_tree_change if workspace else _require_tree_change

    branch_sha = http.ref(branch)
    if branch_sha is None:
        publication["branch_state"] = "absent"
        if http.find_pulls(branch):
            raise GitHubError("a previous pull request already used the repair branch")
        publication["mutation_requests"] += 1
        if workspace:
            changes = {
                **edit.after_files,
                **dict.fromkeys(edit.before_files.keys() - edit.after_files.keys()),
            }
            tree = http.create_tree(base_tree, changes, workspace_limit=workspace_limit)
        else:
            tree = http.create_tree(base_tree, edit.after_files)
        require_tree_change(before, _tree_entries(http, tree), edit)
        publication["mutation_requests"] += 1
        branch_sha = http.create_commit(tree, expected_head, message)
        commit, commit_tree = _commit_tree(http, branch_sha)
        _require_repair_commit(commit, commit_tree, expected_head, tree, message)
        _require_fresh_base(http, base, expected_head)
        publication["branch_state"] = "requested"
        # A timeout or a concurrent publisher can leave the intended ref in place.
        publication["mutation_requests"] += 1
        with suppress(GitHubError):
            http.create_branch(branch, branch_sha)
        _require_fresh_branch(http, branch, branch_sha)
    else:
        commit, tree = _commit_tree(http, branch_sha)
        require_tree_change(before, _tree_entries(http, tree), edit)
        _require_repair_commit(commit, tree, expected_head, tree, message)
    publication.update(branch_state="confirmed", repair_commit=branch_sha)

    number = _matching_pull(
        http.find_pulls(branch), profile, branch, base, expected_head, branch_sha, title, body
    )
    if number is None:
        publication["pull_request_state"] = "absent"
        _require_fresh_branch(http, branch, branch_sha)
        _require_fresh_base(http, base, expected_head)
        publication["pull_request_state"] = "requested"
        publication["mutation_requests"] += 1
        try:
            created = http.create_pull(branch, base, title, body)
        except GitHubError:
            # Read once after an ambiguous response. A second POST could duplicate the PR.
            matches = http.find_pulls(branch)
        else:
            matches = [created]
        number = _matching_pull(
            matches, profile, branch, base, expected_head, branch_sha, title, body
        )
        if number is None:
            raise GitHubError("pull request creation could not be confirmed")

    publication.update(
        pull_request_state="confirmed",
        pull_request_number=number,
        pull_request_url=f"https://github.com/{profile.repository}/pull/{number}",
    )
    _require_fresh_branch(http, branch, branch_sha)
    _require_fresh_base(http, base, expected_head)
    publication["status"] = "published"
