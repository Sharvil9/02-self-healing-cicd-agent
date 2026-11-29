"""Durable local pending work for the authorized GitHub failure poller and worker."""

from __future__ import annotations

import fcntl
import os
import sqlite3
import stat
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from .github_checkpoint import _private_parent
from .github_gateway import _SHA256, GitHubProfile, _matches, _positive_id, _sha
from .github_http import GitHubError
from .github_write_http import _check_branch

if TYPE_CHECKING:
    from .github_discovery import DiscoveredFailure

MAX_PENDING_READBACK = 100
MAX_WORKER_ATTEMPTS = 2
_APPLICATION_ID = 0x53484349
_SCHEMA_VERSION = 1
_WORKER_SCHEMA_VERSION = 2
_STATE_FILE_LOCK = threading.Lock()
_FINISH_RESULTS = frozenset({"published", "unverified", "blocked"})
_RECOVERY_LIMIT = "interrupted_limit"
_DUPLICATE_HEAD = "duplicate_head"
_TERMINAL_RESULTS = _FINISH_RESULTS | {_RECOVERY_LIMIT, _DUPLICATE_HEAD}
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
_WORKER_PROFILE_SCHEMA = """
    CREATE TABLE worker_profile (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        base_branch TEXT NOT NULL,
        functions_sha256 TEXT NOT NULL,
        job_name TEXT NOT NULL,
        step_name TEXT NOT NULL
    )
"""
_WORKER_JOBS_SCHEMA = """
    CREATE TABLE worker_jobs (
        repository_id INTEGER NOT NULL,
        run_id INTEGER NOT NULL,
        run_attempt INTEGER NOT NULL,
        head_sha TEXT NOT NULL,
        attempts INTEGER NOT NULL,
        result TEXT,
        PRIMARY KEY (repository_id, run_id, run_attempt)
    ) WITHOUT ROWID
"""
_ONE_RUNNING_JOB = """
    CREATE UNIQUE INDEX one_running_job ON worker_jobs (repository_id) WHERE result IS NULL
"""
_PUBLISHED_HEAD = """
    CREATE INDEX published_worker_head ON worker_jobs (repository_id, head_sha)
    WHERE result = 'published'
"""
_WORKER_ROW = "SELECT run_id, run_attempt, head_sha, attempts, result FROM worker_jobs"


@dataclass(frozen=True, slots=True)
class WorkerJob:
    """One authorized run attempt selected by a durable worker lease."""

    run_id: int
    run_attempt: int
    head_sha: str
    attempts: int
    result: str | None

    @property
    def status(self) -> str:
        return "running" if self.result is None else "terminal"

    @property
    def recovering(self) -> bool:
        return self.result is None and self.attempts > 1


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


def _queue_identity(profile: GitHubProfile, workflow_id: int) -> tuple:
    if not _positive_id(workflow_id):
        raise GitHubError("failure queue requires a valid workflow ID")
    return (
        profile.repository_id, profile.repository, workflow_id,
        profile.workflow_path, profile.workflow_sha256,
    )


def _verify_profile(connection: sqlite3.Connection, identity: tuple) -> int:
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
        version = _SCHEMA_VERSION
    elif application_id != _APPLICATION_ID or version not in (
        _SCHEMA_VERSION, _WORKER_SCHEMA_VERSION,
    ):
        raise GitHubError("failure queue state has an unsupported schema")
    saved = connection.execute(
        "SELECT repository_id, repository, workflow_id, workflow_path, workflow_sha256 "
        "FROM queue_profile WHERE singleton = 1",
    ).fetchone()
    if saved != identity:
        raise GitHubError("failure queue state belongs to a different authorized workflow")
    return version


@contextmanager
def _queue_connection(path: Path) -> Iterator[sqlite3.Connection]:
    try:
        with closing(sqlite3.connect(
            path.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=5,
        )) as connection:
            connection.execute("PRAGMA synchronous = FULL")
            yield connection
    except sqlite3.Error:
        raise GitHubError("failure queue transaction could not be completed") from None


@contextmanager
def _transaction(connection: sqlite3.Connection) -> Iterator[None]:
    try:
        connection.execute("BEGIN IMMEDIATE")
        with connection:
            yield
    except sqlite3.Error:
        raise GitHubError("failure queue transaction could not be completed") from None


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
    identity = _queue_identity(profile, workflow_id)
    rows = []
    for failure in failures:
        metadata = _failure_metadata(failure.run_id, failure.run_attempt, failure.head_sha)
        rows.append((
            profile.repository_id,
            metadata["run_id"],
            metadata["run_attempt"],
            metadata["head_sha"],
        ))
    with _queue_connection(_prepare_state(state)) as connection, _transaction(connection):
        version = _verify_profile(connection, identity)
        inserted = _insert(connection, sorted(rows))
        query = (
            "SELECT run_id, run_attempt, head_sha FROM pending_failures "
            "WHERE repository_id = ?"
        )
        if version == _WORKER_SCHEMA_VERSION:
            query += (
                " AND NOT EXISTS (SELECT 1 FROM worker_jobs"
                " WHERE worker_jobs.repository_id = pending_failures.repository_id"
                " AND worker_jobs.run_id = pending_failures.run_id"
                " AND worker_jobs.run_attempt = pending_failures.run_attempt"
                " AND worker_jobs.result IS NOT NULL)"
            )
        pending = [_failure_metadata(*row) for row in connection.execute(
            query + " ORDER BY run_id, run_attempt LIMIT ?",
            (profile.repository_id, MAX_PENDING_READBACK),
        )]
    return inserted, pending


def _verify_worker_profile(connection: sqlite3.Connection, version: int, identity: tuple) -> None:
    if version == _SCHEMA_VERSION:
        connection.execute(_WORKER_PROFILE_SCHEMA)
        connection.execute(_WORKER_JOBS_SCHEMA)
        connection.execute(_ONE_RUNNING_JOB)
        connection.execute(_PUBLISHED_HEAD)
        connection.execute("INSERT INTO worker_profile VALUES (1, ?, ?, ?, ?)", identity)
        connection.execute(f"PRAGMA user_version = {_WORKER_SCHEMA_VERSION}")
    saved = connection.execute(
        "SELECT base_branch, functions_sha256, job_name, step_name "
        "FROM worker_profile WHERE singleton = 1",
    ).fetchone()
    if saved != identity:
        raise GitHubError("failure queue belongs to a different worker authorization profile")


def _worker_job(row: tuple) -> WorkerJob:
    run_id, run_attempt, head_sha, attempts, result = row
    _failure_metadata(run_id, run_attempt, head_sha)
    if (
        type(attempts) is not int
        or not 0 <= attempts <= MAX_WORKER_ATTEMPTS
        or (attempts == 0) != (result == _DUPLICATE_HEAD)
        or (result is not None and result not in _TERMINAL_RESULTS)
    ):
        raise GitHubError("failure queue contains invalid worker metadata")
    return WorkerJob(run_id, run_attempt, head_sha, attempts, result)


class RepairWorkerQueue:
    """Work selection whose durable transitions require the worker lock."""

    def __init__(self, connection: sqlite3.Connection, repository_id: int) -> None:
        self._connection = connection
        self._repository_id = repository_id
        self._selected: WorkerJob | None = None

    def _verify_queued(self, run_id: int, run_attempt: int, head_sha: str) -> None:
        saved = self._connection.execute(
            "SELECT head_sha FROM pending_failures "
            "WHERE repository_id = ? AND run_id = ? AND run_attempt = ?",
            (self._repository_id, run_id, run_attempt),
        ).fetchone()
        if saved != (head_sha,):
            raise GitHubError("worker selection does not match the durable failure queue")

    def _update(self, original: WorkerJob, updated: WorkerJob) -> None:
        result = self._connection.execute(
            "UPDATE worker_jobs SET attempts = ?, result = ? "
            "WHERE repository_id = ? AND run_id = ? AND run_attempt = ? "
            "AND head_sha = ? AND attempts = ? AND result IS NULL",
            (
                updated.attempts, updated.result, self._repository_id, original.run_id,
                original.run_attempt, original.head_sha, original.attempts,
            ),
        )
        if result.rowcount != 1:
            raise GitHubError("failure queue worker selection has changed")

    def _claim(self, selected: DiscoveredFailure | None) -> WorkerJob | None:
        active = self._connection.execute(
            _WORKER_ROW + " WHERE repository_id = ? AND result IS NULL",
            (self._repository_id,),
        ).fetchone()
        if active is not None:
            job = _worker_job(active)
            self._verify_queued(job.run_id, job.run_attempt, job.head_sha)
            updated = (
                replace(job, result=_RECOVERY_LIMIT) if job.attempts == MAX_WORKER_ATTEMPTS
                else replace(job, attempts=job.attempts + 1)
            )
            self._update(job, updated)
            return updated
        if selected is None:
            return None

        run_id, run_attempt, head_sha = selected.run_id, selected.run_attempt, selected.head_sha
        _failure_metadata(run_id, run_attempt, head_sha)
        self._verify_queued(run_id, run_attempt, head_sha)
        existing = self._connection.execute(
            _WORKER_ROW + " WHERE repository_id = ? AND run_id = ? AND run_attempt = ?",
            (self._repository_id, run_id, run_attempt),
        ).fetchone()
        if existing is not None:
            job = _worker_job(existing)
            if job.head_sha != head_sha:
                raise GitHubError("worker selection has inconsistent head provenance")
            return job
        published = self._connection.execute(
            "SELECT 1 FROM worker_jobs WHERE repository_id = ? "
            "AND head_sha = ? AND result = 'published' LIMIT 1",
            (self._repository_id, head_sha),
        ).fetchone()
        attempts, result = (0, _DUPLICATE_HEAD) if published else (1, None)
        self._connection.execute(
            "INSERT INTO worker_jobs VALUES (?, ?, ?, ?, ?, ?)",
            (self._repository_id, run_id, run_attempt, head_sha, attempts, result),
        )
        return WorkerJob(run_id, run_attempt, head_sha, attempts, result)

    def claim(self, selected: DiscoveredFailure | None) -> WorkerJob | None:
        """Recover the active job or start the exact queued selection once."""
        if self._selected is not None and self._selected.result is None:
            raise GitHubError("failure queue worker already selected a job for this invocation")
        with _transaction(self._connection):
            job = self._claim(selected)
        self._selected = job
        return job

    def finish(self, job: WorkerJob, result: str) -> WorkerJob:
        """Record a bounded terminal result for the currently claimed job."""
        if self._selected != job or job.result is not None or result not in _FINISH_RESULTS:
            raise GitHubError("worker requires its active selection and a valid terminal result")
        updated = replace(job, result=result)
        with _transaction(self._connection):
            self._update(job, updated)
        self._selected = updated
        return updated


@contextmanager
def _worker_lock(path: Path) -> Iterator[None]:
    try:
        descriptor = os.open(
            path.with_name(path.name + ".worker.lock"),
            os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600,
        )
    except OSError:
        raise GitHubError("cannot open the private failure queue worker lock") from None
    try:
        _check_state_file(os.fstat(descriptor))
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise GitHubError("another worker already holds the failure queue lock") from None
        except OSError:
            raise GitHubError("cannot lock the private failure queue worker state") from None
        yield
    finally:
        os.close(descriptor)


@contextmanager
def open_worker(
    state: Path, profile: GitHubProfile, workflow_id: int,
    base_branch: str, functions_sha256: str,
) -> Iterator[RepairWorkerQueue]:
    """Hold the exclusive queue lock across a complete worker invocation."""
    identity = _queue_identity(profile, workflow_id)
    _check_branch(base_branch)
    if not _matches(functions_sha256, _SHA256):
        raise GitHubError("worker requires an authorized function scope fingerprint")
    path = _prepare_state(state)
    with _worker_lock(path), _queue_connection(path) as connection:
        with _transaction(connection):
            version = _verify_profile(connection, identity)
            _verify_worker_profile(connection, version, (
                base_branch, functions_sha256, profile.job_name, profile.step_name,
            ))
        yield RepairWorkerQueue(connection, profile.repository_id)
