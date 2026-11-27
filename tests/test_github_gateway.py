"""Mocked transport tests for the GitHub intake authorization boundary."""

from __future__ import annotations

import base64
import hashlib
from dataclasses import replace

import pytest

from self_healing_ci.contracts import ContentTrust
from self_healing_ci.github_gateway import (
    MAX_JOB_LOG_BYTES,
    MAX_PYTHON_FILE_BYTES,
    MAX_PYTHON_FILES,
    MAX_TREE_ENTRIES,
    GitHubActionsGateway,
    GitHubProfile,
)
from self_healing_ci.github_http import GitHubError

REPO = "Acme/example-python"
ROOT = f"/repos/{REPO}"
REPO_ID = 12
RUN_ID = 442
JOB_ID = 601
WORKFLOW_ID = 312
ATTEMPT = 2
STEP = 5
HEAD = "1" * 40
TREE = "2" * 40
WORKFLOW_PATH = ".github/workflows/ci.yml"
WORKFLOW = b"name: Python\non: push\n"
SOURCE = b"def total(values):\n    return sum(values) + 1\n"
TEST = b"from adder import total\n\ndef test_total():\n    assert total([1, 2]) == 3\n"
RUN_URL = f"{ROOT}/actions/runs/{RUN_ID}"
JOBS_URL = f"{RUN_URL}/attempts/{ATTEMPT}/jobs?per_page=20"
COMMIT_URL = f"{ROOT}/git/commits/{HEAD}"
TREE_URL = f"{ROOT}/git/trees/{TREE}?recursive=1"
LOG_URL = f"{ROOT}/actions/jobs/{JOB_ID}/logs"
REPOSITORY = {"id": REPO_ID, "full_name": REPO, "fork": False}
PROFILE = GitHubProfile(
    REPO, REPO_ID, WORKFLOW_PATH, hashlib.sha256(WORKFLOW).hexdigest(), "pytest", "Run pytest"
)
LOG = (
    b"2026-03-10T10:02:20.9999999Z unrelated output marker-should-stay-private\n"
    b"2026-03-10T10:02:21Z FAILED tests/test_adder.py::test_total"
    b" - AssertionError: sensitive-free-text-not-forwarded\n"
    b"2026-03-10T10:02:21Z \x1b[31m1 failed in 0.01s\x1b[0m\n"
)


def _blob(path, data):
    sha = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
    entry = {"path": path, "sha": sha, "size": len(data), "type": "blob", "mode": "100644"}
    response = {
        "sha": sha,
        "size": len(data),
        "encoding": "base64",
        "content": base64.encodebytes(data).decode(),
    }
    return entry, response


def _folder(path):
    return {"path": path, "sha": "3" * 40, "type": "tree", "mode": "040000"}


class FakeHTTP:
    def __init__(self):
        self.calls = []
        self.log = LOG
        self.run = {
            "id": RUN_ID,
            "status": "completed",
            "conclusion": "failure",
            "event": "push",
            "repository": dict(REPOSITORY),
            "head_repository": dict(REPOSITORY),
            "head_branch": "main",
            "head_sha": HEAD,
            "head_commit": {"id": HEAD, "tree_id": TREE},
            "workflow_id": WORKFLOW_ID,
            "path": f"{WORKFLOW_PATH}@main",
            "run_attempt": ATTEMPT,
            "referenced_workflows": [],
            "jobs_url": "https://elsewhere.example/ignored",
        }
        self.job = {
            "id": JOB_ID,
            "name": "pytest",
            "run_id": RUN_ID,
            "run_attempt": ATTEMPT,
            "head_sha": HEAD,
            "status": "completed",
            "conclusion": "failure",
            "labels": ["ubuntu-latest"],
            "steps": [
                {"name": "Checkout", "number": 1, "status": "completed", "conclusion": "success"},
                {"name": "Run pytest", "number": STEP,
                 "status": "completed", "conclusion": "failure"},
            ],
        }
        self.jobs = {"total_count": 1, "jobs": [self.job]}
        self.tree = {"sha": TREE, "truncated": False, "tree": [_folder("src"), _folder("tests")]}
        self.commit = {"sha": HEAD, "tree": {"sha": TREE}}
        self.responses = {
            ROOT: dict(REPOSITORY),
            RUN_URL: self.run,
            JOBS_URL: self.jobs,
            COMMIT_URL: self.commit,
            TREE_URL: self.tree,
        }
        self.add_blob(WORKFLOW_PATH, WORKFLOW)
        self.add_blob("src/adder.py", SOURCE)
        self.add_blob("tests/test_adder.py", TEST)

    def add_blob(self, path, data):
        entry, response = _blob(path, data)
        self.tree["tree"].append(entry)
        self.responses[f"{ROOT}/git/blobs/{entry['sha']}"] = response
        return entry, response

    def get_json(self, path):
        self.calls.append(path)
        return self.responses[path]

    def get_job_log(self, path):
        self.calls.append(path)
        assert path == LOG_URL
        return self.log


@pytest.fixture
def http():
    return FakeHTTP()


def _read(http, profile=PROFILE):
    return GitHubActionsGateway(http, profile).retrieve_workflow_failure(REPO, RUN_ID)


def test_reads_failed_attempt_and_exact_commit_without_forwarding_raw_log(http):
    http.add_blob("README.md", b"ignored\n")
    http.add_blob("pyproject.toml", b"also ignored\n")
    result = _read(http)
    assert result.files == {"src/adder.py": SOURCE, "tests/test_adder.py": TEST}
    assert result.evidence.trust == ContentTrust.UNTRUSTED
    assert result.evidence.commit_sha == HEAD
    assert result.evidence.workflow_run_id == RUN_ID
    assert result.evidence.log_excerpt == "GitHub Actions pytest reported 1 failed test(s)."
    assert result.evidence.failed_command == "python -m pytest -q"
    assert result.metadata["job_id"] == JOB_ID
    assert result.metadata["run_attempt"] == ATTEMPT
    assert result.metadata["pytest_failed_count"] == 1
    assert result.metadata["job_log_bytes"] == len(LOG)
    assert "marker-should-stay-private" not in repr(result)
    assert "sensitive-free-text-not-forwarded" not in repr(result)
    assert "return sum" not in repr(result)
    assert http.calls[:5] == [ROOT, RUN_URL, JOBS_URL, COMMIT_URL, TREE_URL]
    assert len(http.calls) == 9
    assert http.calls[-1] == LOG_URL


@pytest.mark.parametrize("suffix", ["", "@refs/heads/main"])
def test_supports_documented_and_bare_workflow_paths(http, suffix):
    http.run["path"] = WORKFLOW_PATH + suffix
    assert _read(http).metadata["workflow_path"] == WORKFLOW_PATH


@pytest.mark.parametrize(
    ("repository", "run_id"), [("Acme/other", RUN_ID), (REPO, True), (REPO, 0)]
)
def test_authorization_checked_before_network(http, repository, run_id):
    with pytest.raises(GitHubError, match="outside the authorized"):
        GitHubActionsGateway(http, PROFILE).retrieve_workflow_failure(repository, run_id)
    assert http.calls == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("repository", "Acme/../example"),
        ("repository_id", True),
        ("workflow_path", ".github/workflows/../ci.yml"),
        ("workflow_sha256", "a" * 40),
        ("job_name", "name\nnew-line"),
        ("step_name", " Run pytest"),
    ],
)
def test_profile_validates_owner_approved_fields(field, value):
    with pytest.raises(GitHubError, match="authorization requires|authorization require"):
        replace(PROFILE, **{field: value})


@pytest.mark.parametrize(
    ("field", "value"), [("id", REPO_ID + 1), ("full_name", "Acme/other"), ("fork", True)]
)
def test_repository_identity_mismatch_stops_before_run(http, field, value):
    http.responses[ROOT][field] = value
    with pytest.raises(GitHubError, match="repository identity"):
        _read(http)
    assert http.calls == [ROOT]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", RUN_ID + 1),
        ("event", "pull_request"),
        ("conclusion", "success"),
        ("status", "in_progress"),
        ("head_repository", {"id": 99, "full_name": REPO, "fork": False}),
        ("path", ".github/workflows/different.yml@main"),
        ("path", f"{WORKFLOW_PATH}@another-branch"),
        ("referenced_workflows", [{"path": "Acme/shared/.github/workflows/base.yml"}]),
        ("run_attempt", None),
        ("workflow_id", False),
        ("head_sha", "main"),
        ("head_commit", {"id": "0" * 40, "tree_id": TREE}),
    ],
)
def test_unapproved_or_incomplete_run_rejected_before_jobs(http, field, value):
    http.run[field] = value
    with pytest.raises(GitHubError):
        _read(http)
    assert http.calls == [ROOT, RUN_URL]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("run_id", RUN_ID + 1),
        ("run_attempt", ATTEMPT + 1),
        ("head_sha", "0" * 40),
        ("name", "lint"),
        ("labels", ["self-hosted", "ubuntu-latest"]),
        ("steps", [
            {"name": "Setup failed", "number": 1, "status": "completed", "conclusion": "failure"}
        ]),
    ],
)
def test_unapproved_job_and_step_rejected_before_source(http, field, value):
    http.job[field] = value
    with pytest.raises(GitHubError):
        _read(http)
    assert http.calls[-1] == JOBS_URL


def test_incomplete_job_pagination_rejected(http):
    http.jobs["total_count"] = 21
    with pytest.raises(GitHubError, match="job list is incomplete"):
        _read(http)


def test_multiple_failures_are_not_arbitrarily_selected(http):
    http.jobs["jobs"].append({**http.job, "id": JOB_ID + 1})
    http.jobs["total_count"] = 2
    with pytest.raises(GitHubError, match="exactly one failed"):
        _read(http)


@pytest.mark.parametrize(("key", "value"), [("sha", "0" * 40), ("tree", {"sha": "0" * 40})])
def test_commit_id_and_tree_match_actions_provenance(http, key, value):
    http.commit[key] = value
    with pytest.raises(GitHubError, match="commit does not match"):
        _read(http)
    assert http.calls[-1] == COMMIT_URL


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("sha", "0" * 40),
        ("truncated", True),
        ("tree", [{"path": "irrelevant"}] * (MAX_TREE_ENTRIES + 1)),
    ],
)
def test_untrusted_tree_must_match_and_fit_limits(http, key, value):
    http.tree[key] = value
    with pytest.raises(GitHubError, match="Git tree|repository tree"):
        _read(http)
    assert http.calls[-1] == TREE_URL


def test_unapproved_workflow_digest_rejected_before_python_content_or_logs(http):
    with pytest.raises(GitHubError, match="workflow digest"):
        _read(http, replace(PROFILE, workflow_sha256="0" * 64))
    assert http.calls[-1] == f"{ROOT}/git/blobs/{_blob(WORKFLOW_PATH, WORKFLOW)[0]['sha']}"
    assert LOG_URL not in http.calls


@pytest.mark.parametrize(
    "path",
    [
        "src/../../outside.py",
        "src//alias.py",
        "src/./alias.py",
        "src/Case/../alias.py",
        "src/folder\\malformed.py",
        "src/pytest.py",
        "src/sitecustomize.py",
        "src/ADDER.py",
        "tests/conftest.py",
        "tests/metadata.json",
        "tests/missing_parent/test_helper.py",
    ],
)
def test_untrusted_python_tree_paths_rejected(http, path):
    http.add_blob(path, b"pass\n")
    with pytest.raises(GitHubError, match="snapshot path|invalid parent"):
        _read(http)
    assert http.calls[-1] == TREE_URL


@pytest.mark.parametrize("mode", ["120000", "160000", "100755"])
def test_nonregular_or_executable_files_are_rejected(http, mode):
    entry, _ = http.add_blob("src/file.py", SOURCE)
    entry["mode"] = mode
    with pytest.raises(GitHubError, match="regular non-executable"):
        _read(http)


def test_file_count_and_cumulative_bytes_bounded(http):
    for index in range(MAX_PYTHON_FILES):
        http.add_blob(f"src/file_{index}.py", b"pass\n")
    with pytest.raises(GitHubError, match="file or byte limits"):
        _read(http)

    http = FakeHTTP()
    for index in range(3):
        http.add_blob(f"src/file_{index}.py", b"x" * 3_000)
    with pytest.raises(GitHubError, match="file or byte limits"):
        _read(http)


def test_file_size_bounded_before_blob_request(http):
    entry, _ = http.add_blob("src/large.py", b"x" * (MAX_PYTHON_FILE_BYTES + 1))
    with pytest.raises(GitHubError, match="blob size"):
        _read(http)
    assert f"{ROOT}/git/blobs/{entry['sha']}" not in http.calls


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"\xff\n", "UTF-8"),
        (b"x = 1\r\n", "NUL-free LF"),
        (b"x = 1\0\n", "NUL-free LF"),
        (b"x = 1", "NUL-free LF"),
        (b"# -----BEGIN RSA PRIVATE KEY-----\n", "possible credential"),
    ],
)
def test_content_is_constrained_after_git_integrity_check(http, data, message):
    http.add_blob("src/extra.py", data)
    with pytest.raises(GitHubError, match=message):
        _read(http)
    assert LOG_URL not in http.calls


def test_blobs_verify_bytes_against_the_exact_object_id(http):
    _, response = http.add_blob("src/extra.py", b"version1\n")
    response["content"] = base64.b64encode(b"version2\n").decode()
    with pytest.raises(GitHubError, match="blob bytes do not match"):
        _read(http)
    assert LOG_URL not in http.calls


@pytest.mark.parametrize(
    ("log", "message"),
    [
        (b"", "missing or exceeds"),
        (b"x" * (MAX_JOB_LOG_BYTES + 1), "missing or exceeds"),
        (b"\xff", "UTF-8"),
        (b"unrelated process failure\n", "supported pytest"),
        (b"ERROR collecting tests/test_adder.py\n1 error in 0.01s\n", "supported pytest"),
    ],
)
def test_log_requires_a_bounded_ordinary_pytest_failure(http, log, message):
    http.log = log
    with pytest.raises(GitHubError, match=message):
        _read(http)
