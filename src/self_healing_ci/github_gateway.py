"""Intake of one explicitly approved GitHub Actions pytest failure."""

from __future__ import annotations

import base64
import binascii
import difflib
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field

from .ci_logs import pytest_failure_count
from .contracts import FailureEvidence
from .github_http import GitHubError, GitHubHTTP

MAX_TREE_ENTRIES = 1_000
MAX_JOBS = 20
MAX_STEPS = 32
MAX_PYTHON_FILES = 12
MAX_PYTHON_FILE_BYTES = 4_096
MAX_SOURCE_BYTES = 8_192
MAX_SOURCE_JSON_BYTES = 12_288
MAX_WORKFLOW_BYTES = 16_384
MAX_JOB_LOG_BYTES = 256_000
_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")
_WORKFLOW = re.compile(r"\.github/workflows/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}\.ya?ml")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.()-]{0,79}")
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./-]{0,127}")
_GIT_SHA = re.compile(r"[0-9a-f]{40}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_COMPONENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
_RESERVED = {"conftest", "sitecustomize", "usercustomize", "__pycache__"}
_TEST_RUNNER_MODULES = sys.stdlib_module_names | {
    "pytest", "_pytest", "iniconfig", "packaging", "pluggy", "pygments",
}
_KNOWN_CREDENTIAL = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    rb"gh[pousr]_[A-Za-z0-9_]{16,}|github_pat_[A-Za-z0-9_]{16,}"
)


def _matches(value: object, pattern: re.Pattern[str]) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _positive_id(value: object) -> bool:
    return type(value) is int and 0 < value < 2**63


def _same_id(value: object, reference: int) -> bool:
    return _positive_id(value) and value == reference


def _object(value: object) -> dict:
    if not isinstance(value, dict):
        raise GitHubError("invalid GitHub response object")
    return value


def _sha(value: object) -> str:
    if not _matches(value, _GIT_SHA):
        raise GitHubError("missing or invalid Git object SHA")
    return value


@dataclass(frozen=True, slots=True)
class GitHubProfile:
    """Owner-approved CI identity and recipe digest, supplied locally."""

    repository: str
    repository_id: int
    workflow_path: str
    workflow_sha256: str
    job_name: str
    step_name: str

    def __post_init__(self) -> None:
        if not _matches(self.repository, _REPOSITORY) or not _positive_id(self.repository_id):
            raise GitHubError("repository authorization requires a canonical name and numeric ID")
        if (
            not _matches(self.workflow_path, _WORKFLOW)
            or not _matches(self.workflow_sha256, _SHA256)
        ):
            raise GitHubError("workflow authorization requires a path and SHA-256")
        for value in (self.job_name, self.step_name):
            if not _matches(value, _NAME) or value != value.strip():
                raise GitHubError("job and step authorization require exact, simple names")


@dataclass(frozen=True, slots=True)
class GitHubFailure:
    """Snapshot bytes for disposable execution and safe workflow metadata."""

    evidence: FailureEvidence
    files: dict[str, bytes] = field(repr=False)
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _Blob:
    sha: str
    size: int


def _blob_entry(entry: dict, limit: int) -> _Blob:
    if entry.get("type") != "blob" or entry.get("mode") != "100644":
        raise GitHubError("snapshot requires regular non-executable files")
    size = entry.get("size")
    if type(size) is not int or not 0 <= size <= limit:
        raise GitHubError("Git blob size exceeds intake limits or is invalid")
    return _Blob(_sha(entry.get("sha")), size)


def _select_tree(tree: dict, workflow_path: str) -> tuple[_Blob, dict[str, _Blob]]:
    entries = tree.get("tree")
    if (
        tree.get("truncated") is not False
        or not isinstance(entries, list)
        or len(entries) > MAX_TREE_ENTRIES
    ):
        raise GitHubError("repository tree is incomplete or exceeds intake limits")

    workflow = None
    folders: set[str] = set()
    seen: set[str] = set()
    files: dict[str, _Blob] = {}
    for value in entries:
        entry = _object(value)
        path = entry.get("path")
        if not isinstance(path, str):
            raise GitHubError("invalid Git tree path")
        if path == workflow_path:
            if workflow is not None:
                raise GitHubError("duplicate workflow tree entry")
            workflow = _blob_entry(entry, MAX_WORKFLOW_BYTES)
            continue

        parts = path.split("/")
        if parts[0].casefold() not in {"src", "tests"}:
            continue
        if parts[0] not in {"src", "tests"} or len(parts) > 8 or len(path) > 220:
            raise GitHubError("unsupported Python snapshot path")
        folder = entry.get("type") == "tree"
        name = parts[-1] if folder else parts[-1].removesuffix(".py")
        components = [*parts[:-1], name]
        if (
            (not folder and (len(parts) == 1 or not path.endswith(".py")))
            or any(not _matches(part, _COMPONENT) for part in components)
            or any(part.casefold() in _RESERVED for part in components)
            or (
                parts[0] == "src" and len(parts) > 1
                and components[1].casefold() in _TEST_RUNNER_MODULES
            )
        ):
            raise GitHubError("unsupported Python snapshot path")
        folded = path.casefold()
        if folded in seen:
            raise GitHubError("duplicate or case-colliding Python snapshot path")
        seen.add(folded)
        if folder:
            if entry.get("mode") != "040000":
                raise GitHubError("invalid Python directory mode")
            folders.add(path)
        else:
            files[path] = _blob_entry(entry, MAX_PYTHON_FILE_BYTES)

    if workflow is None:
        raise GitHubError("approved workflow path missing at failed commit")
    if not {"src", "tests"} <= folders or not any(path.startswith("src/") for path in files):
        raise GitHubError("unsupported Python layout: expected source and test directories")
    if not any(
        path.startswith("tests/") and path.rsplit("/", 1)[-1].startswith("test_")
        for path in files
    ):
        raise GitHubError("unsupported Python layout: no test modules")
    for path in (*folders, *files):
        if "/" in path and path.rsplit("/", 1)[0] not in folders:
            raise GitHubError("Python snapshot tree has an invalid parent directory")
    source_bytes = sum(blob.size for blob in files.values())
    if len(files) > MAX_PYTHON_FILES or source_bytes > MAX_SOURCE_BYTES:
        raise GitHubError("Python snapshot exceeds intake file or byte limits")
    return workflow, files


class GitHubActionsGateway:
    """Read Actions and Git objects through a repo-scoped App transport."""

    def __init__(self, http: GitHubHTTP, profile: GitHubProfile) -> None:
        self._http = http
        self._profile = profile
        self._repo_path = f"/repos/{profile.repository}"

    def _repo_matches(self, value: object) -> bool:
        response = _object(value)
        return (
            _same_id(response.get("id"), self._profile.repository_id)
            and response.get("full_name") == self._profile.repository
            and response.get("fork") is False
        )

    def _run(self, run_id: int) -> tuple[str, str, str, int, int]:
        response = self._http.get_json(f"{self._repo_path}/actions/runs/{run_id}")
        if not all(
            (
                _same_id(response.get("id"), run_id),
                self._repo_matches(response.get("repository")),
                self._repo_matches(response.get("head_repository")),
                response.get("event") == "push",
                response.get("status") == "completed",
                response.get("conclusion") == "failure",
            )
        ):
            raise GitHubError("expected a completed failed same-repository push workflow run")
        path = self._profile.workflow_path
        branch = response.get("head_branch")
        if (
            not _matches(branch, _BRANCH)
            or any(part in {"", ".", ".."} for part in branch.split("/"))
            or response.get("path") not in (path, f"{path}@{branch}", f"{path}@refs/heads/{branch}")
            or response.get("referenced_workflows") not in (None, [])
        ):
            raise GitHubError("unsupported workflow identity or referenced workflow")
        attempt, workflow_id = response.get("run_attempt"), response.get("workflow_id")
        if not _positive_id(attempt) or not _positive_id(workflow_id):
            raise GitHubError("workflow run is missing an attempt or workflow ID")
        commit = _object(response.get("head_commit"))
        head_sha = _sha(response.get("head_sha"))
        if commit.get("id") != head_sha:
            raise GitHubError("workflow head commit identity mismatch")
        return head_sha, _sha(commit.get("tree_id")), branch, attempt, workflow_id

    def _job(self, run_id: int, attempt: int, head_sha: str) -> tuple[int, int]:
        response = self._http.get_json(
            f"{self._repo_path}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page={MAX_JOBS}"
        )
        jobs, total = response.get("jobs"), response.get("total_count")
        if (
            not isinstance(jobs, list)
            or type(total) is not int
            or not 0 < total == len(jobs) <= MAX_JOBS
        ):
            raise GitHubError("workflow job list is incomplete or exceeds intake limits")
        jobs = [_object(job) for job in jobs]
        if any(
            job.get("status") != "completed"
            or job.get("conclusion") not in ("success", "skipped", "failure")
            for job in jobs
        ):
            raise GitHubError("workflow job list contains an unsupported job outcome")
        failed = [job for job in jobs if job.get("conclusion") == "failure"]
        if len(failed) != 1 or failed[0].get("name") != self._profile.job_name:
            raise GitHubError("expected exactly one failed, approved pytest job")
        job = failed[0]
        job_id, labels = job.get("id"), job.get("labels")
        if (
            not _positive_id(job_id)
            or not _same_id(job.get("run_id"), run_id)
            or ("run_attempt" in job and not _same_id(job.get("run_attempt"), attempt))
            or job.get("head_sha") != head_sha
            or not isinstance(labels, list)
            or not 0 < len(labels) <= 16
            or any(
                not isinstance(label, str) or label.casefold() == "self-hosted" for label in labels
            )
        ):
            raise GitHubError("job provenance mismatch or unsupported self-hosted runner")
        steps = job.get("steps")
        if not isinstance(steps, list) or not 0 < len(steps) <= MAX_STEPS:
            raise GitHubError("workflow job steps are missing or exceed intake limits")
        failed_steps = [
            step for value in steps if (step := _object(value)).get("conclusion") == "failure"
        ]
        if len(failed_steps) != 1:
            raise GitHubError("expected exactly one failed, approved pytest step")
        step = failed_steps[0]
        step_number = step.get("number")
        if (
            step.get("status") != "completed"
            or step.get("name") != self._profile.step_name
            or not _positive_id(step_number)
        ):
            raise GitHubError("expected exactly one failed, approved pytest step")
        return job_id, step_number

    def _read_blob(self, blob: _Blob) -> bytes:
        response = self._http.get_json(f"{self._repo_path}/git/blobs/{blob.sha}")
        if (
            response.get("sha") != blob.sha
            or type(response.get("size")) is not int
            or response.get("size") != blob.size
            or response.get("encoding") != "base64"
            or not isinstance(response.get("content"), str)
        ):
            raise GitHubError("Git blob response does not match authorized tree entry")
        encoded = response["content"].replace("\n", "")
        if len(encoded) != 4 * ((blob.size + 2) // 3):
            raise GitHubError("Git blob encoding size mismatch")
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            raise GitHubError("invalid Git blob encoding") from None
        digest = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        if len(data) != blob.size or digest != blob.sha:
            raise GitHubError("Git blob bytes do not match authorized tree entry")
        return data

    def _snapshot(self, head_sha: str, tree_sha: str) -> tuple[dict[str, bytes], int]:
        commit = self._http.get_json(f"{self._repo_path}/git/commits/{head_sha}")
        if commit.get("sha") != head_sha or _object(commit.get("tree")).get("sha") != tree_sha:
            raise GitHubError("Git commit does not match run provenance")
        tree = self._http.get_json(f"{self._repo_path}/git/trees/{tree_sha}?recursive=1")
        if tree.get("sha") != tree_sha:
            raise GitHubError("Git tree does not match commit provenance")
        workflow, selected = _select_tree(tree, self._profile.workflow_path)
        if hashlib.sha256(self._read_blob(workflow)).hexdigest() != self._profile.workflow_sha256:
            raise GitHubError("workflow at failed commit does not match approved workflow digest")

        files = {path: self._read_blob(blob) for path, blob in sorted(selected.items())}
        context = {}
        for path, data in files.items():
            if b"\x00" in data or b"\r" in data or (data and not data.endswith(b"\n")):
                raise GitHubError("Python snapshot requires NUL-free LF text")
            if _KNOWN_CREDENTIAL.search(data):
                raise GitHubError("possible credential in Python snapshot")
            try:
                context[path] = data.decode("utf-8")
            except UnicodeDecodeError:
                raise GitHubError("Python snapshot requires UTF-8 text") from None
        if len(json.dumps(context, ensure_ascii=False).encode()) > MAX_SOURCE_JSON_BYTES:
            raise GitHubError("Python snapshot exceeds serialized context limit")
        return files, sum(map(len, files.values()))

    def investigation_history(self, failure: GitHubFailure, path: str | None) -> object:
        """Inspect immutable commit metadata or a snapshot path in the sole parent."""
        head = failure.evidence.commit_sha
        current = self._http.get_json(f"{self._repo_path}/git/commits/{_sha(head)}")
        parents = current.get("parents")
        if current.get("sha") != head or not isinstance(parents, list) or len(parents) > 8:
            raise GitHubError("invalid investigation commit provenance")
        identities = [_sha(_object(value).get("sha")) for value in parents]
        if path is None:
            return {"head": head, "parents": identities}
        if path not in failure.files or len(identities) != 1:
            return {"available": False}
        parent = identities[0]
        commit = self._http.get_json(f"{self._repo_path}/git/commits/{parent}")
        tree_sha = _sha(_object(commit.get("tree")).get("sha"))
        tree = self._http.get_json(f"{self._repo_path}/git/trees/{tree_sha}?recursive=1")
        entries = tree.get("tree")
        if (commit.get("sha") != parent or tree.get("sha") != tree_sha
                or tree.get("truncated") is not False or not isinstance(entries, list)
                or len(entries) > MAX_TREE_ENTRIES):
            raise GitHubError("invalid investigation parent tree")
        matches = [_object(entry) for entry in entries if _object(entry).get("path") == path]
        if len(matches) != 1:
            return {"available": False}
        before = self._read_blob(_blob_entry(matches[0], MAX_PYTHON_FILE_BYTES))
        if _KNOWN_CREDENTIAL.search(before):
            return {"available": False}
        return "".join(difflib.unified_diff(
            before.decode().splitlines(True), failure.files[path].decode().splitlines(True),
            fromfile="parent/" + path, tofile="head/" + path, n=2,
        ))

    def retrieve_workflow_failure(self, repository: str, run_id: int) -> GitHubFailure:
        if repository != self._profile.repository or not _positive_id(run_id):
            raise GitHubError("repository or run is outside the authorized intake profile")
        if not self._repo_matches(self._http.get_json(self._repo_path)):
            raise GitHubError("GitHub repository identity does not match owner authorization")
        head_sha, tree_sha, branch, attempt, workflow_id = self._run(run_id)
        job_id, step_number = self._job(run_id, attempt, head_sha)
        files, source_bytes = self._snapshot(head_sha, tree_sha)
        raw_log = self._http.get_job_log(f"{self._repo_path}/actions/jobs/{job_id}/logs")
        if not isinstance(raw_log, bytes) or not 0 < len(raw_log) <= MAX_JOB_LOG_BYTES:
            raise GitHubError("job log is missing or exceeds intake limits")
        try:
            log = raw_log.decode("utf-8")
        except UnicodeDecodeError:
            raise GitHubError("job log is not UTF-8") from None
        failed_count = pytest_failure_count(log)
        if failed_count is None:
            raise GitHubError("job log does not establish a supported pytest test failure")
        return GitHubFailure(
            evidence=FailureEvidence(
                delivery_id=f"github-run-{run_id}-attempt-{attempt}-job-{job_id}",
                repository=repository,
                commit_sha=head_sha,
                workflow_run_id=run_id,
                failed_command="python -m pytest -q",
                log_excerpt=f"GitHub Actions pytest reported {failed_count} failed test(s).",
            ),
            files=files,
            metadata={
                "repository": repository,
                "repository_id": self._profile.repository_id,
                "workflow_id": workflow_id,
                "workflow_path": self._profile.workflow_path,
                "workflow_sha256": self._profile.workflow_sha256,
                "run_id": run_id,
                "run_attempt": attempt,
                "run_event": "push",
                "run_conclusion": "failure",
                "head_sha": head_sha,
                "head_branch": branch,
                "tree_sha": tree_sha,
                "job_id": job_id,
                "job_name": self._profile.job_name,
                "step_number": step_number,
                "step_name": self._profile.step_name,
                "job_log_bytes": len(raw_log),
                "pytest_failed_count": failed_count,
                "python_file_count": len(files),
                "python_source_bytes": source_bytes,
            },
        )
