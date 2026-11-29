"""Keep exact verified repair bytes in an owner-local file for isolated replay."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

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
from .patches import PatchRejected, candidate_paths

_MAX_CHECKPOINT_BYTES = 128_000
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
_VALIDATION_FIELDS = (
    "passed", "exit_code", "timed_out", "output_limited",
    "image_id", "cleanup_confirmed", "pytest_passed_count",
)


@dataclass(frozen=True, slots=True)
class SavedCheckpoint:
    """Untrusted replay input. The controller must revalidate it before publication."""

    candidate: PatchCandidate = field(repr=False)
    patch_sha256: str
    candidate_sha256: str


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


def _patch_digest(candidate: PatchCandidate) -> str:
    try:
        declared = candidate.changed_paths
        if len(declared) != 1 or candidate_paths(candidate) != declared:
            raise PatchRejected("candidate must change one path")
        patch = candidate.patch.encode("utf-8")
    except (TypeError, ValueError):
        raise GitHubError("repair checkpoint must contain one canonical source diff") from None
    if _KNOWN_CREDENTIAL.search(patch):
        raise GitHubError("repair checkpoint diff appears to contain a credential")
    return hashlib.sha256(patch).hexdigest()


def save_checkpoint(
    path: Path,
    provenance: dict,
    candidate: PatchCandidate,
    candidate_sha256: str,
    validation: dict,
) -> None:
    """Sync exact verified bytes, then install the file atomically without replacement."""
    if candidate.producer != K2_MODEL or not _matches(candidate_sha256, _SHA256):
        raise GitHubError("repair checkpoint requires K2 candidate provenance and a source digest")
    data = (json.dumps({
        "schema": 1,
        "provenance": _provenance(provenance),
        "patch": candidate.patch,
        "path": candidate.changed_paths[0] if candidate.changed_paths else None,
        "patch_sha256": _patch_digest(candidate),
        "candidate_sha256": candidate_sha256,
        "validation": _validation_record(validation),
    }, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(data) > _MAX_CHECKPOINT_BYTES:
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


def _read_checkpoint(path: Path) -> bytes:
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
                    or not 0 < info.st_size <= _MAX_CHECKPOINT_BYTES
                ):
                    raise GitHubError("repair checkpoint must be a bounded caller-owned 0600 file")
                raw = stream.read(_MAX_CHECKPOINT_BYTES + 1)
    except OSError:
        raise GitHubError("cannot read repair checkpoint securely") from None
    if not raw or len(raw) > _MAX_CHECKPOINT_BYTES:
        raise GitHubError("repair checkpoint exceeds the byte limit")
    return raw


def load_checkpoint(path: Path, provenance: dict) -> SavedCheckpoint:
    """Match the saved proposal to freshly authenticated immutable GitHub metadata."""
    raw = _read_checkpoint(path)
    try:
        value = _decode_json(raw)
    except GitHubError:
        raise GitHubError("repair checkpoint contains invalid JSON") from None
    if (
        not isinstance(value, dict) or value.keys() != _FIELDS
        or type(value["schema"]) is not int or value["schema"] != 1
    ):
        raise GitHubError("repair checkpoint has an unsupported schema")
    if _provenance(value["provenance"]) != _provenance(provenance):
        raise GitHubError("repair checkpoint does not match the approved failed run")
    _validation_record(value["validation"])
    patch, changed_path = value["patch"], value["path"]
    if (
        not isinstance(patch, str)
        or not patch.strip()
        or not isinstance(changed_path, str)
        or not _matches(value["candidate_sha256"], _SHA256)
    ):
        raise GitHubError("repair checkpoint contains an invalid candidate")
    candidate = PatchCandidate(patch, (changed_path,), "Replay the verified K2 patch", K2_MODEL)
    digest = _patch_digest(candidate)
    if digest != value["patch_sha256"]:
        raise GitHubError("repair checkpoint patch digest does not match its exact bytes")
    return SavedCheckpoint(candidate, digest, value["candidate_sha256"])
