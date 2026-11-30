"""Keep exact verified repair bytes in an owner-local file for isolated replay."""

from __future__ import annotations

import hashlib
import json
import keyword
import os
import secrets
import stat
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from .contracts import PatchCandidate
from .github_gateway import (
    _BRANCH,
    _GIT_SHA,
    _KNOWN_CREDENTIAL,
    _REPOSITORY,
    _SHA256,
    _WORKFLOW,
    _matches,
    _positive_id,
)
from .github_http import GitHubError, _decode_json
from .llama_model import K2_MODEL
from .patches import PatchRejected, _validate_source_path, candidate_paths
from .policy import PatchSafetyPolicy
from .workspace import hashes

if TYPE_CHECKING:
    from .candidate_workspace import WorkspacePolicy

_MAX_CHECKPOINT_BYTES = 128_000
_MAX_WORKSPACE_CHECKPOINT_BYTES = 1_100_000
_ID_FIELDS = ("repository_id", "run_id", "run_attempt", "job_id")
_TEXT_FIELDS = {
    "repository": _REPOSITORY,
    "workflow_path": _WORKFLOW,
    "workflow_sha256": _SHA256,
    "head_sha": _GIT_SHA,
    "head_branch": _BRANCH,
    "tree_sha": _GIT_SHA,
}
_FIELDS = {
    "schema", "provenance", "patch", "path", "patch_sha256", "candidate_sha256", "validation",
}
_BODY_FIELDS = (_FIELDS - {"path"}) | {"paths", "authorized_functions"}
_WORKSPACE_FIELDS = {
    "schema", "provenance", "policy", "original_sha256", "delta", "delta_sha256", "validation",
    "oracle_sha256",
}
_VALIDATION_FIELDS = (
    "passed", "exit_code", "timed_out", "output_limited",
    "image_id", "cleanup_confirmed", "pytest_passed_count",
)


@dataclass(frozen=True, slots=True)
class SavedCheckpoint:
    """Untrusted replay input. The controller must revalidate it before publication."""

    candidate: PatchCandidate = field(repr=False)
    patch_sha256: str
    candidate_sha256: str | dict[str, str]
    authorized_functions: dict[str, frozenset[str]] | None = None

    @property
    def content_digests(self) -> dict[str, str]:
        if isinstance(self.candidate_sha256, str):
            return {self.candidate.changed_paths[0]: self.candidate_sha256}
        return self.candidate_sha256


@dataclass(frozen=True, slots=True)
class SavedWorkspaceCheckpoint:
    """Exact workspace bytes recovered for fresh protected verification."""

    files: dict[str, bytes] = field(repr=False)
    delta_sha256: str
    policy: WorkspacePolicy
    provenance: dict
    oracle_sha256: str


@contextmanager
def _private_parent(path: Path) -> Iterator[int]:
    if path.name in {"", ".", "..", ".git"}:
        raise GitHubError("repair checkpoint requires a file path outside Git")
    try:
        parent = path.parent.resolve(strict=True)
    except (OSError, RuntimeError):
        raise GitHubError("repair checkpoint requires an existing private directory") from None
    if any(os.path.lexists(directory / ".git") for directory in (parent, *parent.parents)):
        raise GitHubError("repair checkpoint must be stored outside a Git checkout")
    descriptor = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(descriptor)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise GitHubError("repair checkpoint directory must be owner-only")
        yield descriptor
    finally:
        os.close(descriptor)


def _require_new_file(path: Path, parent: int) -> None:
    try:
        os.stat(path.name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return
    raise GitHubError("repair checkpoint already exists")


def check_checkpoint_destination(path: Path) -> None:
    """Fail before inference when the caller cannot use a new private destination."""
    try:
        with _private_parent(path) as parent:
            _require_new_file(path, parent)
    except OSError:
        raise GitHubError("cannot check repair checkpoint destination") from None


def _provenance(value: object) -> dict:
    if (
        not isinstance(value, dict)
        or any(not _positive_id(value.get(name)) for name in _ID_FIELDS)
        or any(not _matches(value.get(name), pattern) for name, pattern in _TEXT_FIELDS.items())
    ):
        raise GitHubError("repair checkpoint provenance is invalid")
    return {name: value[name] for name in (*_ID_FIELDS, *_TEXT_FIELDS)}


def _validation_record(value: object) -> dict:
    if (
        not isinstance(value, dict)
        or value.get("passed") is not True
        or type(value.get("exit_code")) is not int
        or value["exit_code"] != 0
        or value.get("timed_out") is not False
        or value.get("output_limited") is not False
        or value.get("cleanup_confirmed") is not True
        or not _positive_id(value.get("pytest_passed_count"))
        or not isinstance(image := value.get("image_id"), str)
        or not image.startswith("sha256:")
        or not _matches(image.removeprefix("sha256:"), _SHA256)
    ):
        raise GitHubError("repair checkpoint requires clean candidate validation evidence")
    return {name: value[name] for name in _VALIDATION_FIELDS}


def _function_scope(functions: Mapping[str, frozenset[str]]) -> dict[str, list[str]]:
    if not 1 <= len(functions) <= PatchSafetyPolicy().max_changed_files:
        raise GitHubError("repair checkpoint requires a bounded function scope")
    scope = {}
    for path, names in functions.items():
        try:
            if not isinstance(path, str) or len(path) > 220:
                raise PatchRejected("invalid source path")
            _validate_source_path(path)
        except PatchRejected:
            raise GitHubError("repair checkpoint requires an eligible Python source path") from None
        if (
            not isinstance(names, frozenset)
            or not names
            or any(
                not isinstance(name, str) or not name.isidentifier() or keyword.iskeyword(name)
                for name in names
            )
        ):
            raise GitHubError("repair checkpoint requires valid authorized function names")
        scope[path] = sorted(names)
    return scope


def _patch_digest(
    candidate: PatchCandidate, scope: dict[str, list[str]] | None,
) -> str:
    try:
        declared = candidate.changed_paths
        if (
            (scope is None and len(declared) != 1)
            or (scope is not None and not set(declared) <= scope.keys())
            or candidate_paths(candidate) != declared
        ):
            raise PatchRejected("candidate paths do not match the authorized scope")
        patch = candidate.patch.encode("utf-8")
    except (TypeError, ValueError):
        raise GitHubError("checkpoint requires a canonical source diff in scope") from None
    if _KNOWN_CREDENTIAL.search(patch):
        raise GitHubError("repair checkpoint diff appears to contain a credential")
    return hashlib.sha256(patch).hexdigest()


def _source_digests(paths: tuple[str, ...], value: object) -> dict[str, str]:
    if isinstance(value, str) and len(paths) == 1:
        value = {paths[0]: value}
    if (
        not isinstance(value, dict)
        or value.keys() != set(paths)
        or any(not _matches(digest, _SHA256) for digest in value.values())
    ):
        raise GitHubError("repair checkpoint requires a digest for each changed source file")
    return value


def save_checkpoint(
    path: Path,
    provenance: dict,
    candidate: PatchCandidate,
    candidate_sha256: str | dict[str, str],
    validation: dict,
    *,
    authorized_functions: Mapping[str, frozenset[str]] | None = None,
) -> None:
    """Sync exact verified bytes, then install the file atomically without replacement."""
    if candidate.producer != K2_MODEL:
        raise GitHubError("repair checkpoint requires K2 candidate provenance")
    scope = _function_scope(authorized_functions) if authorized_functions is not None else None
    patch_digest = _patch_digest(candidate, scope)
    paths = candidate.changed_paths
    digests = _source_digests(paths, candidate_sha256)
    record = {
        "provenance": _provenance(provenance),
        "patch": candidate.patch,
        "patch_sha256": patch_digest,
        "validation": _validation_record(validation),
    }
    if scope is None:
        record.update(schema=1, path=paths[0], candidate_sha256=digests[paths[0]])
    else:
        record.update(schema=2, paths=paths, candidate_sha256=digests, authorized_functions=scope)
    _write_checkpoint(path, record, _MAX_CHECKPOINT_BYTES)


def _write_checkpoint(path: Path, record: dict, limit: int) -> None:
    data = (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(data) > limit:
        raise GitHubError("repair checkpoint exceeds the byte limit")
    try:
        with _private_parent(path) as parent:
            _require_new_file(path, parent)
            temporary = f".repair-checkpoint-{secrets.token_hex(16)}"
            descriptor = os.open(
                temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
                dir_fd=parent,
            )
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    os.fchmod(stream.fileno(), 0o600)
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.link(temporary, path.name, src_dir_fd=parent, dst_dir_fd=parent,
                        follow_symlinks=False)
            finally:
                os.unlink(temporary, dir_fd=parent)
            os.fsync(parent)
    except FileExistsError:
        raise GitHubError("repair checkpoint already exists") from None
    except OSError:
        raise GitHubError("cannot store repair checkpoint securely") from None


def _read_checkpoint(path: Path, limit: int = _MAX_CHECKPOINT_BYTES) -> bytes:
    try:
        with _private_parent(path) as parent:
            descriptor = os.open(
                path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent,
            )
            with os.fdopen(descriptor, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) != 0o600
                    or not 0 < info.st_size <= limit
                ):
                    raise GitHubError("repair checkpoint must be a bounded caller-owned 0600 file")
                raw = stream.read(limit + 1)
    except OSError:
        raise GitHubError("cannot read repair checkpoint securely") from None
    if not raw or len(raw) > limit:
        raise GitHubError("repair checkpoint exceeds the byte limit")
    return raw


def load_checkpoint(
    path: Path,
    provenance: dict,
    *,
    authorized_functions: Mapping[str, frozenset[str]] | None = None,
) -> SavedCheckpoint:
    """Match the saved proposal to freshly authenticated immutable GitHub metadata."""
    raw = _read_checkpoint(path)
    try:
        value = _decode_json(raw)
    except GitHubError:
        raise GitHubError("repair checkpoint contains invalid JSON") from None
    scope = _function_scope(authorized_functions) if authorized_functions is not None else None
    fields, schema = (_FIELDS, 1) if scope is None else (_BODY_FIELDS, 2)
    if not isinstance(value, dict) or value.keys() != fields or type(value["schema"]) is not int:
        raise GitHubError("repair checkpoint has an unsupported schema")
    if value["schema"] != schema or (scope is not None and value["authorized_functions"] != scope):
        raise GitHubError("repair checkpoint does not match the authorized function scope")
    if _provenance(value["provenance"]) != _provenance(provenance):
        raise GitHubError("repair checkpoint does not match the approved failed run")
    _validation_record(value["validation"])
    patch = value["patch"]
    paths = [value["path"]] if scope is None else value["paths"]
    digests = value["candidate_sha256"]
    if (
        not isinstance(patch, str)
        or not patch.strip()
        or not isinstance(paths, list)
        or not 1 <= len(paths) <= PatchSafetyPolicy().max_changed_files
        or any(not isinstance(path, str) or not 0 < len(path) <= 220 for path in paths)
        or (scope is None and not _matches(digests, _SHA256))
        or (scope is not None and not isinstance(digests, dict))
    ):
        raise GitHubError("repair checkpoint contains an invalid candidate")
    candidate = PatchCandidate(patch, tuple(paths), "Replay the verified K2 patch", K2_MODEL)
    digest = _patch_digest(candidate, scope)
    _source_digests(candidate.changed_paths, digests)
    if digest != value["patch_sha256"]:
        raise GitHubError("repair checkpoint patch digest does not match its exact bytes")
    bound_scope = {key: frozenset(names) for key, names in scope.items()} if scope else None
    return SavedCheckpoint(candidate, digest, digests, bound_scope)


def _workspace_handoff(
    original: dict[str, bytes], files: dict[str, bytes], policy: WorkspacePolicy,
) -> tuple[dict[str, bytes | None], str]:
    from .candidate_workspace import workspace_delta, workspace_diff

    try:
        delta = workspace_delta(original, files, policy)
    except ValueError as error:
        raise GitHubError("candidate exceeds the authorized workspace scope") from error
    if not delta:
        raise GitHubError("workspace candidate contains no changes")
    diff = workspace_diff(original, files).encode()
    return delta, hashlib.sha256(diff).hexdigest()


def _workspace_policy_record(policy: WorkspacePolicy) -> dict:
    # JSON round-trip makes the tuple-valued roots agree after reopening the checkpoint.
    return json.loads(json.dumps(asdict(policy)))


def save_workspace_checkpoint(
    path: Path, provenance: dict, original: dict[str, bytes], files: dict[str, bytes],
    validation: dict, *, workspace_policy: WorkspacePolicy, oracle_sha256: str,
) -> None:
    """Keep only changed bytes and their exact authorization outside the checkout."""
    if not _matches(oracle_sha256, _SHA256):
        raise GitHubError("workspace checkpoint requires the approved independent check digest")
    delta, digest = _workspace_handoff(original, files, workspace_policy)
    _write_checkpoint(path, {
        "schema": 3,
        "provenance": _provenance(provenance),
        "policy": _workspace_policy_record(workspace_policy),
        "original_sha256": hashes(original),
        "delta": {key: data.decode("utf-8") if data is not None else None
                  for key, data in delta.items()},
        "delta_sha256": digest,
        "validation": _validation_record(validation),
        "oracle_sha256": oracle_sha256,
    }, _MAX_WORKSPACE_CHECKPOINT_BYTES)


def load_workspace_checkpoint(
    path: Path, provenance: dict, original: dict[str, bytes], *,
    workspace_policy: WorkspacePolicy, oracle_sha256: str,
) -> SavedWorkspaceCheckpoint:
    """Reconstruct a policy-bound candidate for fresh isolated verification."""
    value = _decode_json(_read_checkpoint(path, _MAX_WORKSPACE_CHECKPOINT_BYTES))
    if (
        not isinstance(value, dict) or value.keys() != _WORKSPACE_FIELDS
        or type(value["schema"]) is not int or value["schema"] != 3
    ):
        raise GitHubError("workspace checkpoint has an unsupported schema")
    bound = _provenance(provenance)
    if (
        _provenance(value["provenance"]) != bound
        or value["original_sha256"] != hashes(original)
        or value["policy"] != _workspace_policy_record(workspace_policy)
        or not _matches(oracle_sha256, _SHA256)
        or value["oracle_sha256"] != oracle_sha256
    ):
        raise GitHubError("workspace checkpoint differs from the approved run or scope")
    _validation_record(value["validation"])
    changes = value["delta"]
    if (
        not isinstance(changes, dict) or not changes
        or len(changes) > workspace_policy.max_changed
        or any(content is not None and not isinstance(content, str) for content in changes.values())
    ):
        raise GitHubError("workspace checkpoint contains an invalid change set")
    files = dict(original)
    expected_delta = {}
    try:
        for key, data in changes.items():
            if data is None:
                del files[key]
                expected_delta[key] = None
            else:
                expected_delta[key] = files[key] = data.encode("utf-8")
    except (KeyError, UnicodeError):
        raise GitHubError("workspace checkpoint changes do not apply to the original") from None
    delta, digest = _workspace_handoff(original, files, workspace_policy)
    if delta != expected_delta or digest != value["delta_sha256"]:
        raise GitHubError("workspace checkpoint digest differs from its exact candidate")
    return SavedWorkspaceCheckpoint(files, digest, workspace_policy, bound, oracle_sha256)
