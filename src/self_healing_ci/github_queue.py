"""Durable local pending work for the authorized GitHub failure poller."""

from __future__ import annotations

import os
import sqlite3
import stat
import threading
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING

from .github_checkpoint import _private_parent
from .github_gateway import GitHubProfile, _positive_id, _sha
from .github_http import GitHubError

if TYPE_CHECKING:
    from .github_discovery import DiscoveredFailure

MAX_PENDING_READBACK = 100
_APPLICATION_ID = 0x53484349
_SCHEMA_VERSION = 1
_STATE_FILE_LOCK = threading.Lock()
_PROFILE_SCHEMA = """
    CREATE TABLE queue_profile (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        repository_id INTEGER NOT NULL,
        repository TEXT NOT NULL,
        workflow_id INTEGER NOT NULL,
        workflow_path TEXT NOT NULL,
        workflow_sha256 TEXT NOT NULL
    )
"""
_FAILURES_SCHEMA = """
    CREATE TABLE pending_failures (
        repository_id INTEGER NOT NULL,
        run_id INTEGER NOT NULL,
        run_attempt INTEGER NOT NULL,
        head_sha TEXT NOT NULL,
        PRIMARY KEY (repository_id, run_id, run_attempt)
    ) WITHOUT ROWID
"""


def _check_state_file(info: os.stat_result) -> None:
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o600
        or info.st_nlink != 1
    ):
        raise GitHubError("failure queue state must be a caller-owned regular 0600 file")


def _prepare_state(state: Path) -> Path:
    try:
        with _private_parent(state) as parent, _STATE_FILE_LOCK:
            try:
                info = os.stat(state.name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                try:
                    fd = os.open(
                        state.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                        0o600, dir_fd=parent,
                    )
                except FileExistsError:
                    pass  # Another process created the file while we checked.
                else:
                    os.close(fd)
                info = os.stat(state.name, dir_fd=parent, follow_symlinks=False)
            resolved = state.parent.resolve(strict=True) / state.name
            current = resolved.lstat()
            sidecars = []
            for suffix in ("-journal", "-wal", "-shm"):
                try:
                    sidecars.append(os.stat(
                        state.name + suffix, dir_fd=parent, follow_symlinks=False,
                    ))
                except FileNotFoundError:
                    continue
    except (OSError, RuntimeError):
        raise GitHubError("failure queue requires an owner-only directory outside Git") from None
    _check_state_file(info)
    for sidecar in sidecars:
        _check_state_file(sidecar)
    if (info.st_dev, info.st_ino) != (current.st_dev, current.st_ino):
        raise GitHubError("failure queue state changed while opening")
    return resolved


def _verify_profile(connection: sqlite3.Connection, identity: tuple) -> None:
    application_id = connection.execute("PRAGMA application_id").fetchone()[0]
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if (application_id, version) == (0, 0):
        if connection.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
            raise GitHubError("failure queue refuses an unrelated SQLite database")
        connection.execute(_PROFILE_SCHEMA)
        connection.execute(_FAILURES_SCHEMA)
        connection.execute("INSERT INTO queue_profile VALUES (1, ?, ?, ?, ?, ?)", identity)
        connection.execute(f"PRAGMA application_id = {_APPLICATION_ID}")
        connection.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
    elif (application_id, version) != (_APPLICATION_ID, _SCHEMA_VERSION):
        raise GitHubError("failure queue state has an unsupported schema")
    saved = connection.execute(
        "SELECT repository_id, repository, workflow_id, workflow_path, workflow_sha256 "
        "FROM queue_profile WHERE singleton = 1",
    ).fetchone()
    if saved != identity:
        raise GitHubError("failure queue state belongs to a different authorized workflow")


def _insert(
    connection: sqlite3.Connection, rows: list[tuple[int, int, int, str]],
) -> list[dict]:
    inserted = []
    for repository_id, run_id, attempt, head_sha in rows:
        result = connection.execute(
            "INSERT INTO pending_failures VALUES (?, ?, ?, ?) "
            "ON CONFLICT (repository_id, run_id, run_attempt) DO NOTHING",
            (repository_id, run_id, attempt, head_sha),
        )
        if result.rowcount:
            inserted.append({"run_id": run_id, "run_attempt": attempt, "head_sha": head_sha})
            continue
        existing = connection.execute(
            "SELECT head_sha FROM pending_failures "
            "WHERE repository_id = ? AND run_id = ? AND run_attempt = ?",
            (repository_id, run_id, attempt),
        ).fetchone()
        if existing != (head_sha,):
            raise GitHubError("failure queue run attempt has inconsistent head provenance")
    return inserted


def _failure_metadata(run_id: int, run_attempt: int, head_sha: str) -> dict:
    if not _positive_id(run_id) or not _positive_id(run_attempt):
        raise GitHubError("failure queue requires valid run IDs and attempts")
    return {"run_id": run_id, "run_attempt": run_attempt, "head_sha": _sha(head_sha)}


def record_failures(
    state: Path,
    profile: GitHubProfile,
    workflow_id: int,
    failures: tuple[DiscoveredFailure, ...],
) -> tuple[list[dict], list[dict]]:
    """Commit newly detected failures and read back the oldest pending attempts."""
    if not _positive_id(workflow_id):
        raise GitHubError("failure queue requires a valid workflow ID")
    rows = []
    for failure in failures:
        metadata = _failure_metadata(failure.run_id, failure.run_attempt, failure.head_sha)
        rows.append((
            profile.repository_id,
            metadata["run_id"],
            metadata["run_attempt"],
            metadata["head_sha"],
        ))
    identity = (
        profile.repository_id, profile.repository, workflow_id,
        profile.workflow_path, profile.workflow_sha256,
    )
    path = _prepare_state(state)
    try:
        with closing(sqlite3.connect(
            path.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=5,
        )) as connection:
            connection.execute("PRAGMA synchronous = FULL")
            connection.execute("BEGIN IMMEDIATE")
            _verify_profile(connection, identity)
            inserted = _insert(connection, sorted(rows))
            pending = [_failure_metadata(*row) for row in connection.execute(
                "SELECT run_id, run_attempt, head_sha FROM pending_failures "
                "WHERE repository_id = ? ORDER BY run_id, run_attempt LIMIT ?",
                (profile.repository_id, MAX_PENDING_READBACK),
            )]
            connection.execute("COMMIT")
    except sqlite3.Error:
        raise GitHubError("failure queue transaction could not be completed") from None
    return inserted, pending
