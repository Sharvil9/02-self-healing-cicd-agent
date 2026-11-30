"""Authorized, revisioned Python candidate snapshots and their exact base delta."""

from __future__ import annotations

import difflib
import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass

from .github_gateway import _COMPONENT, _KNOWN_CREDENTIAL, _RESERVED, _TEST_RUNNER_MODULES

_FILE_COMPONENT = re.compile(r"\.?[A-Za-z0-9_][A-Za-z0-9_.-]*")
_PROTECTED = _RESERVED | {"test", "tests", "fixtures"}
_EDIT_FIELDS = {"path", "kind", "expected", "replacement"}


def _reserved_source(parts: list[str]) -> bool:
    return any(part.casefold() in _PROTECTED for part in parts) or (
        len(parts) > 1 and parts[1].casefold() in _TEST_RUNNER_MODULES
    )


@dataclass(frozen=True, slots=True)
class WorkspacePolicy:
    """Owner-selected Python source prefixes, permissions, and hard budgets."""

    roots: tuple[str, ...] = ("src/",)
    allow_create: bool = False
    allow_delete: bool = False
    max_changed: int = 12
    max_files: int = 100
    max_file_bytes: int = 100_000
    max_total_bytes: int = 500_000
    max_batch: int = 8
    max_revisions: int = 32

    def __post_init__(self) -> None:
        if type(self.roots) is not tuple or not 1 <= len(self.roots) <= 32:
            raise ValueError("workspace requires bounded authorized source roots")
        for root in self.roots:
            if type(root) is not str or len(root) > 220 or not root.endswith("/"):
                raise ValueError("workspace roots must be canonical source prefixes")
            parts = root[:-1].split("/")
            if (
                parts[0] != "src" or len(parts) > 11
                or any(not _COMPONENT.fullmatch(part) for part in parts)
                or _reserved_source(parts)
            ):
                raise ValueError("workspace roots must be canonical source prefixes")
        if type(self.allow_create) is not bool or type(self.allow_delete) is not bool:
            raise ValueError("workspace create and delete permissions must be boolean")
        budgets = (
            (self.max_changed, 100), (self.max_files, 100), (self.max_file_bytes, 100_000),
            (self.max_total_bytes, 500_000), (self.max_batch, 32), (self.max_revisions, 64),
        )
        if any(type(value) is not int or not 1 <= value <= ceiling for value, ceiling in budgets):
            raise ValueError("workspace resource limits are outside supported ranges")


def _canonical_path(path: str) -> list[str]:
    if type(path) is not str or len(path) > 220:
        raise ValueError("workspace path must be canonical")
    parts = path.split("/")
    if len(parts) > 12 or any(
        not _FILE_COMPONENT.fullmatch(part) or part.casefold() == ".git" for part in parts
    ):
        raise ValueError("workspace path must be canonical")
    return parts


def _authorize(path: str, policy: WorkspacePolicy) -> None:
    parts = _canonical_path(path)
    if (
        not any(path.startswith(root) for root in policy.roots)
        or not path.endswith(".py")
        or any(not _COMPONENT.fullmatch(part) for part in (*parts[:-1], parts[-1][:-3]))
        or _reserved_source([*parts[:-1], parts[-1][:-3]])
        or parts[-1].casefold().startswith("test_")
        or parts[-1].casefold().endswith("_test.py")
    ):
        raise ValueError("workspace edit is outside the approved Python source scope")


def _path_inventory(paths: set[str]) -> set[str]:
    spelling: dict[str, str] = {}
    folders: set[str] = set()
    for path in sorted(paths):
        parts = path.split("/")
        for index in range(1, len(parts) + 1):
            prefix = "/".join(parts[:index])
            folded = prefix.casefold()
            if spelling.setdefault(folded, prefix) != prefix:
                raise ValueError("workspace paths collide under case folding")
            if index < len(parts):
                folders.add(prefix)
    if folders & paths:
        raise ValueError("workspace path is both a file and a directory")
    return folders


def _check_files(files: Mapping[str, bytes], policy: WorkspacePolicy) -> None:
    if len(files) > policy.max_files:
        raise ValueError("workspace file count exceeds the authorized limit")
    total = 0
    for path, data in files.items():
        _canonical_path(path)
        if type(data) is not bytes or len(data) > policy.max_file_bytes:
            raise ValueError("workspace file exceeds the byte limit")
        total += len(data)
        if total > policy.max_total_bytes:
            raise ValueError("workspace exceeds the total byte limit")
        if _KNOWN_CREDENTIAL.search(data):
            raise ValueError("possible credential in workspace content")
        if path.endswith(".py"):
            if b"\r" in data or b"\x00" in data or (data and not data.endswith(b"\n")):
                raise ValueError("workspace Python source requires NUL-free LF text")
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                raise ValueError("workspace Python source requires UTF-8 text") from None
    folders = {folder.casefold() for folder in _path_inventory(set(files))}
    if any(
        path.startswith("src/") and path.endswith(".py") and path[:-3].casefold() in folders
        for path in files
    ):
        raise ValueError("workspace source module collides with a package")


def workspace_delta(
    original: Mapping[str, bytes], candidate: Mapping[str, bytes], policy: WorkspacePolicy,
) -> dict[str, bytes | None]:
    """Validate exact before/after bytes for replay and return scoped writes/deletions."""
    _check_files(original, policy)
    _check_files(candidate, policy)
    paths = set(original) | set(candidate)
    _path_inventory(paths)
    delta = {path: candidate.get(path) for path in sorted(paths)
             if candidate.get(path) != original.get(path)}
    if len(delta) > policy.max_changed:
        raise ValueError("workspace changed-file budget exceeded")
    for path, data in delta.items():
        _authorize(path, policy)
        if path not in original and not policy.allow_create:
            raise ValueError("workspace file creation is not authorized")
        if data is None and not policy.allow_delete:
            raise ValueError("workspace file deletion is not authorized")
    return delta


def workspace_diff(
    original: Mapping[str, bytes], candidate: Mapping[str, bytes], path: str | None = None,
) -> str:
    """Return the canonical change relative to the immutable base."""
    paths = set(original) | set(candidate)
    if path is not None:
        _canonical_path(path)
        if path not in paths:
            raise ValueError("workspace diff path does not exist")
        paths = {path}
    result = []
    for name in sorted(paths):
        before, after = original.get(name), candidate.get(name)
        if before == after:
            continue
        result.append(f"diff --git a/{name} b/{name}\n")
        if before is None:
            result.append("new file mode 100644\n")
        elif after is None:
            result.append("deleted file mode 100644\n")
        result.extend(difflib.unified_diff(
            (before or b"").decode().splitlines(keepends=True),
            (after or b"").decode().splitlines(keepends=True),
            fromfile="/dev/null" if before is None else f"a/{name}",
            tofile="/dev/null" if after is None else f"b/{name}",
        ))
    return "".join(result)


class CandidateWorkspace:
    """A private candidate map whose revisions cannot mutate the base or one another."""

    def __init__(self, original: Mapping[str, bytes], policy: WorkspacePolicy) -> None:
        base = dict(original)
        _check_files(base, policy)
        self.policy = policy
        self._revisions = [base]

    @property
    def revision(self) -> int:
        return len(self._revisions) - 1

    def snapshot(self) -> dict[str, bytes]:
        return self._revisions[-1].copy()

    def _check_revision(self, expected_revision: int) -> None:
        if type(expected_revision) is not int or expected_revision != self.revision:
            raise ValueError("workspace revision is stale")
        if self.revision >= self.policy.max_revisions:
            raise ValueError("workspace revision budget exhausted")

    def _commit(self, files: dict[str, bytes]) -> int:
        if files == self._revisions[-1]:
            raise ValueError("workspace edit would make no changes")
        workspace_delta(self._revisions[0], files, self.policy)
        self._revisions.append(files)
        return self.revision

    def _apply(self, files: dict[str, bytes], change: dict) -> None:
        if type(change) is not dict or change.keys() != _EDIT_FIELDS or not all(
            type(value) is str for value in change.values()
        ):
            raise ValueError("workspace edit fields are invalid")
        path, kind = change["path"], change["kind"]
        expected, replacement = change["expected"], change["replacement"]
        _authorize(path, self.policy)
        current = files.get(path)
        if kind == "delete":
            if not self.policy.allow_delete:
                raise ValueError("workspace file deletion is not authorized")
            if current is None or replacement or hashlib.sha256(current).hexdigest() != expected:
                raise ValueError("workspace delete requires the exact current file digest")
            del files[path]
            return
        if max(len(expected), len(replacement)) > self.policy.max_file_bytes:
            raise ValueError("workspace edit text exceeds the byte limit")
        if kind == "create":
            if not self.policy.allow_create:
                raise ValueError("workspace file creation is not authorized")
            if current is not None or expected:
                raise ValueError("workspace create requires an absent path")
            text = replacement
        elif kind == "replace":
            if current is None or not expected or expected == replacement:
                raise ValueError("workspace replace requires an existing unique fragment")
            source = current.decode()
            start = source.find(expected)
            if start < 0 or source.find(expected, start + 1) >= 0:
                raise ValueError("workspace replace requires an existing unique fragment")
            text = source.replace(expected, replacement, 1)
        else:
            raise ValueError("unknown workspace edit kind")
        try:
            data = text.encode()
        except UnicodeEncodeError:
            raise ValueError("workspace Python source requires UTF-8 text") from None
        if len(data) > self.policy.max_file_bytes:
            raise ValueError("workspace file exceeds the byte limit")
        files[path] = data

    def edit(self, expected_revision: int, changes: list[dict]) -> int:
        """Apply a bounded batch against one revision or leave it entirely unchanged."""
        self._check_revision(expected_revision)
        if type(changes) is not list or not 1 <= len(changes) <= self.policy.max_batch:
            raise ValueError("workspace edit batch size exceeds the authorized limit")
        files = self.snapshot()
        for change in changes:
            self._apply(files, change)
        return self._commit(files)

    def revert(self, expected_revision: int, to_revision: int) -> int:
        """Restore historical bytes into a new revision so stale tools stay stale."""
        self._check_revision(expected_revision)
        if type(to_revision) is not int or not 0 <= to_revision < self.revision:
            raise ValueError("workspace revert requires an earlier revision")
        return self._commit(self._revisions[to_revision].copy())

    def changed_paths(self) -> tuple[str, ...]:
        base, current = self._revisions[0], self._revisions[-1]
        return tuple(path for path in sorted(set(base) | set(current))
                     if base.get(path) != current.get(path))

    def diff(self, path: str | None = None) -> str:
        return workspace_diff(self._revisions[0], self._revisions[-1], path)
