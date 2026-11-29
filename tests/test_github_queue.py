"""Test persistent GitHub failure deduplication and atomic recovery."""

import sqlite3
import stat
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from types import SimpleNamespace

import pytest

from self_healing_ci.github_gateway import GitHubProfile
from self_healing_ci.github_http import GitHubError
from self_healing_ci.github_queue import (
    MAX_PENDING_READBACK,
    MAX_WORKER_ATTEMPTS,
    open_worker,
    record_failures,
)

PROFILE = GitHubProfile(
    "example/sample", 17, ".github/workflows/ci.yml", "a" * 64, "pytest", "Run pytest",
)
WORKFLOW = 10
HEAD = "1" * 40
FUNCTIONS_SHA = "c" * 64


def failure(run_id: int, run_attempt: int = 1, head_sha: str = HEAD):
    return SimpleNamespace(run_id=run_id, run_attempt=run_attempt, head_sha=head_sha)


@pytest.fixture
def state(tmp_path):
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    return private / "failures.sqlite3"


def test_new_attempts_are_deduplicated_and_recovered_in_order(state):
    first = failure(19)
    second = failure(17, 2)
    retry = failure(19, 2)
    new, pending = record_failures(state, PROFILE, WORKFLOW, (first, second, first, retry))
    assert new == pending == [vars(second), vars(first), vars(retry)]
    assert stat.S_IMODE(state.stat().st_mode) == 0o600
    assert record_failures(state, PROFILE, WORKFLOW, ()) == ([], pending)
    assert record_failures(state, PROFILE, WORKFLOW, (first, retry)) == ([], pending)


@pytest.mark.parametrize(("field", "value"), [
    ("repository", "example/other"),
    ("repository_id", 18),
    ("workflow_id", 11),
    ("workflow_path", ".github/workflows/other.yml"),
    ("workflow_sha256", "b" * 64),
])
def test_scope_mismatch_cannot_change_existing_queue(state, field, value):
    found = failure(19)
    record_failures(state, PROFILE, WORKFLOW, (found,))
    profile = PROFILE if field == "workflow_id" else replace(PROFILE, **{field: value})
    workflow = value if field == "workflow_id" else WORKFLOW
    with pytest.raises(GitHubError, match="different authorized workflow"):
        record_failures(state, profile, workflow, (failure(20),))
    assert record_failures(state, PROFILE, WORKFLOW, ()) == ([], [vars(found)])


def test_conflicting_head_rolls_back_earlier_rows_in_the_poll(state):
    found = failure(19)
    record_failures(state, PROFILE, WORKFLOW, (found,))
    with pytest.raises(GitHubError, match="inconsistent head"):
        record_failures(state, PROFILE, WORKFLOW, (failure(16), failure(19, head_sha="2" * 40)))
    assert record_failures(state, PROFILE, WORKFLOW, ()) == ([], [vars(found)])


def test_retains_all_new_rows_and_bounds_pending_readback(state):
    total = MAX_PENDING_READBACK + 10
    found = tuple(failure(run_id) for run_id in reversed(range(1, total + 1)))
    new, pending = record_failures(state, PROFILE, WORKFLOW, found)
    assert len(new) == total
    assert pending == new[:MAX_PENDING_READBACK]
    assert record_failures(state, PROFILE, WORKFLOW, (found[0],)) == ([], pending)


def test_concurrent_polls_queue_one_copy(state):
    found = failure(32)

    def poll():
        return record_failures(state, PROFILE, WORKFLOW, (found,))

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = [executor.submit(poll), executor.submit(poll)]
        first, second = [result.result() for result in results]
    assert first[1] == second[1] == [vars(found)]
    assert first[0] + second[0] == [vars(found)]


def test_reopens_committed_rows_after_interrupted_writer(state):
    found = failure(19)
    record_failures(state, PROFILE, WORKFLOW, (found,))
    script = """
import os
import sqlite3
import sys
connection = sqlite3.connect(sys.argv[1], isolation_level=None)
connection.execute("BEGIN IMMEDIATE")
connection.execute("INSERT INTO pending_failures VALUES (?, ?, ?, ?)", (17, 20, 1, "2" * 40))
os._exit(0)
"""
    subprocess.run([sys.executable, "-c", script, str(state)], check=True, timeout=10)
    assert record_failures(state, PROFILE, WORKFLOW, ()) == ([], [vars(found)])


@pytest.mark.parametrize("unsafe", [
    "shared-directory", "public-file", "symlink", "journal-symlink", "checkout",
])
def test_state_requires_private_directory_and_safe_file(state, unsafe):
    if unsafe == "shared-directory":
        state.parent.chmod(0o750)
    elif unsafe == "public-file":
        state.touch(mode=0o644)
        state.chmod(0o644)
    elif unsafe in {"symlink", "journal-symlink"}:
        target = state.with_name("other.sqlite3")
        target.touch(mode=0o600)
        link = state.with_name(state.name + "-journal") if unsafe == "journal-symlink" else state
        link.symlink_to(target)
    else:
        (state.parent / ".git").mkdir()
    with pytest.raises(GitHubError, match="failure queue"):
        record_failures(state, PROFILE, WORKFLOW, (failure(19),))


def test_existing_unrelated_database_is_preserved(state):
    with closing(sqlite3.connect(state)) as connection, connection:
        connection.execute("CREATE TABLE unrelated (name TEXT)")
    state.chmod(0o600)
    original = state.read_bytes()
    with pytest.raises(GitHubError, match="refuses an unrelated"):
        record_failures(state, PROFILE, WORKFLOW, (failure(19),))
    assert state.read_bytes() == original


def test_corrupt_pending_metadata_is_rejected_and_rolls_back_new_rows(state):
    record_failures(state, PROFILE, WORKFLOW, (failure(19),))
    with closing(sqlite3.connect(state)) as connection, connection:
        connection.execute("UPDATE pending_failures SET head_sha = 'unsafe text'")
    with pytest.raises(GitHubError, match="invalid Git object SHA"):
        record_failures(state, PROFILE, WORKFLOW, (failure(20),))
    with closing(sqlite3.connect(state)) as connection:
        assert connection.execute("SELECT run_id FROM pending_failures").fetchall() == [(19,)]


def test_worker_migrates_existing_watcher_queue_and_preserves_terminal_outcome(state):
    found = failure(19)
    record_failures(state, PROFILE, WORKFLOW, (found,))
    with closing(sqlite3.connect(state)) as connection:
        assert connection.execute("PRAGMA user_version").fetchone() == (1,)
    with open_worker(state, PROFILE, WORKFLOW, "main", FUNCTIONS_SHA) as worker:
        assert worker.claim(None) is None
        job = worker.claim(found)
        assert (job.run_id, job.run_attempt, job.head_sha, job.attempts, job.status) == (
            found.run_id, found.run_attempt, found.head_sha, 1, "running",
        )
        assert not job.recovering
        with pytest.raises(GitHubError, match="already selected"):
            worker.claim(found)
        assert worker.finish(job, "published").result == "published"
    assert record_failures(state, PROFILE, WORKFLOW, (found,)) == ([], [])
    with open_worker(state, PROFILE, WORKFLOW, "main", FUNCTIONS_SHA) as worker:
        assert worker.claim(None) is None
        existing = worker.claim(found)
        assert (existing.status, existing.result, existing.attempts) == ("terminal", "published", 1)


@pytest.mark.parametrize("scope", ["branch", "functions", "job", "step"])
def test_worker_scope_is_bound_across_invocations(state, scope):
    with open_worker(state, PROFILE, WORKFLOW, "main", FUNCTIONS_SHA):
        pass
    profile = PROFILE
    if scope == "job":
        profile = replace(PROFILE, job_name="other")
    if scope == "step":
        profile = replace(PROFILE, step_name="other")
    with (
        pytest.raises(GitHubError, match="different worker authorization"),
        open_worker(
            state, profile, WORKFLOW,
            "release" if scope == "branch" else "main",
            "d" * 64 if scope == "functions" else FUNCTIONS_SHA,
        ),
    ):
        pytest.fail("reopened worker with a different authorization")
    with open_worker(state, PROFILE, WORKFLOW, "main", FUNCTIONS_SHA) as worker:
        assert worker.claim(None) is None


def test_worker_lock_excludes_same_queue_even_via_parent_alias(state):
    alias = state.parent.parent / "alias"
    alias.symlink_to(state.parent, target_is_directory=True)
    with open_worker(state, PROFILE, WORKFLOW, "main", FUNCTIONS_SHA):
        with (
            pytest.raises(GitHubError, match="another worker"),
            open_worker(alias / state.name, PROFILE, WORKFLOW, "main", FUNCTIONS_SHA),
        ):
            pytest.fail("acquired active worker")
        # The invocation lock covers the worker. Discovery can still commit a short transaction.
        assert record_failures(state, PROFILE, WORKFLOW, (failure(22),))[0]


def test_worker_refuses_a_symlinked_lock(state):
    target = state.with_name("other")
    target.touch(mode=0o600)
    state.with_name(state.name + ".worker.lock").symlink_to(target)
    with (
        pytest.raises(GitHubError, match="private failure queue worker lock"),
        open_worker(state, PROFILE, WORKFLOW, "main", FUNCTIONS_SHA),
    ):
        pytest.fail("acquired a symlinked lock")
    assert target.read_bytes() == b""


def test_restart_recovers_claim_after_process_exit_then_exhausts_budget(state):
    selected, later = failure(19), failure(20)
    record_failures(state, PROFILE, WORKFLOW, (selected, later))
    script = """
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from self_healing_ci.github_gateway import GitHubProfile
from self_healing_ci.github_queue import open_worker
profile = GitHubProfile(
    "example/sample", 17, ".github/workflows/ci.yml", "a" * 64, "pytest", "Run pytest",
)
with open_worker(Path(sys.argv[1]), profile, 10, "main", "c" * 64) as worker:
    job = worker.claim(SimpleNamespace(run_id=19, run_attempt=1, head_sha="1" * 40))
    assert job.attempts == 1
    os._exit(3)
"""
    interrupted = subprocess.run(
        [sys.executable, "-c", script, str(state)], check=False, timeout=10,
    )
    assert interrupted.returncode == 3
    with open_worker(state, PROFILE, WORKFLOW, "main", FUNCTIONS_SHA) as worker:
        restored = worker.claim(later)
        assert (restored.run_id, restored.attempts, restored.status) == (
            selected.run_id, MAX_WORKER_ATTEMPTS, "running",
        )
        assert restored.recovering
    with open_worker(state, PROFILE, WORKFLOW, "main", FUNCTIONS_SHA) as worker:
        spent = worker.claim(None)
        assert (spent.status, spent.result, spent.attempts) == (
            "terminal", "interrupted_limit", MAX_WORKER_ATTEMPTS,
        )
        assert worker.claim(selected) == spent
        next_job = worker.claim(later)
        assert next_job.run_id == later.run_id and next_job.attempts == 1


@pytest.mark.parametrize("first_result", ["published", "unverified"])
def test_worker_deduplicates_published_head_across_runs_and_attempts(state, first_result):
    initial, rerun, another, other_head = (
        failure(19), failure(19, 2), failure(20), failure(21, head_sha="2" * 40),
    )
    record_failures(state, PROFILE, WORKFLOW, (initial, rerun, another, other_head))
    with open_worker(state, PROFILE, WORKFLOW, "main", FUNCTIONS_SHA) as worker:
        worker.finish(worker.claim(initial), first_result)
    with open_worker(state, PROFILE, WORKFLOW, "main", FUNCTIONS_SHA) as worker:
        assert worker.claim(initial).result == first_result
        second = worker.claim(rerun)
        if first_result == "unverified":
            assert second.status == "running" and second.attempts == 1
            return
        assert (second.status, second.result, second.attempts) == ("terminal", "duplicate_head", 0)
        assert worker.claim(another).result == "duplicate_head"
        assert worker.claim(other_head).status == "running"
    assert record_failures(state, PROFILE, WORKFLOW, (rerun, another)) == ([], [vars(other_head)])


def test_worker_refuses_unqueued_or_stale_selection(state):
    found = failure(19)
    record_failures(state, PROFILE, WORKFLOW, (found,))
    with open_worker(state, PROFILE, WORKFLOW, "main", FUNCTIONS_SHA) as worker:
        with pytest.raises(GitHubError, match="does not match"):
            worker.claim(failure(20))
        with pytest.raises(GitHubError, match="does not match"):
            worker.claim(failure(19, head_sha="2" * 40))
        job = worker.claim(found)
        with pytest.raises(GitHubError, match="active selection"):
            worker.finish(replace(job, run_attempt=2), "blocked")
        with pytest.raises(GitHubError, match="valid terminal result"):
            worker.finish(job, "untrusted diagnostic")
        assert worker.finish(job, "blocked").status == "terminal"
