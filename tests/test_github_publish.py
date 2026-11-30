import hashlib
from copy import deepcopy
from dataclasses import replace
from difflib import unified_diff
from unittest.mock import Mock

import pytest

from self_healing_ci.candidate_workspace import WorkspacePolicy
from self_healing_ci.contracts import FailureEvidence, PatchCandidate
from self_healing_ci.github_checkpoint import (
    SavedCheckpoint,
    load_workspace_checkpoint,
    save_workspace_checkpoint,
)
from self_healing_ci.github_gateway import GitHubFailure, GitHubProfile
from self_healing_ci.github_http import GitHubError
from self_healing_ci.github_intake import VALIDATOR_IMAGE
from self_healing_ci.github_publish import eligible_workspace, publish_verified, publish_workspace
from self_healing_ci.isolation import ValidationResult
from self_healing_ci.k2_runtime import K2_SHA256, LLAMA_BUILD
from self_healing_ci.llama_model import K2_MODEL
from self_healing_ci.workspace import hashes

REPO = "example/python-ci"
REPO_ID = 128
HEAD = "a" * 40
BASE_TREE = "b" * 40
REPAIR_TREE = "c" * 40
REPAIR_COMMIT = "d" * 40
BRANCH = "codex/repair-72-aaaaaaaaaaaa"
PATH = "src/calc.py"
ORIGINAL = b"def total(value):\n    return value + 1\n"
REPAIRED = b"def total(value):\n    return value + 2\n"
PATCH = (
    "diff --git a/src/calc.py b/src/calc.py\n"
    "--- a/src/calc.py\n"
    "+++ b/src/calc.py\n"
    "@@ -1,2 +1,2 @@\n"
    " def total(value):\n"
    "-    return value + 1\n"
    "+    return value + 2\n"
)
SECOND_PATH = "src/nested/discount.py"
SECOND_ORIGINAL = b"def discount(amount):\n    return amount\n"
BODY_REPAIRED = {
    PATH: b"def total(value):\n    result = value + 2\n    return result\n",
    SECOND_PATH: (
        b"def discount(amount):\n    if amount > 0:\n        return amount - 1\n    return 0\n"
    ),
}
BODY_SCOPE = {PATH: frozenset({"total"}), SECOND_PATH: frozenset({"discount"})}
EXPLICIT_BASE = "maintenance/next"
ORACLE_SHA = "a" * 64


def _validation(exit_code, stdout):
    return {
        "exit_code": exit_code,
        "passed": exit_code == 0,
        "timed_out": False,
        "output_limited": False,
        "stdout": stdout,
        "stderr": "",
        "metadata": {
            "backend": "docker",
            "image_id": VALIDATOR_IMAGE,
            "cleanup_confirmed": True,
        },
    }


@pytest.fixture
def handoff():
    profile = GitHubProfile(REPO, REPO_ID, ".github/workflows/ci.yml", "1" * 64, "pytest", "pytest")
    files = {PATH: ORIGINAL, "tests/test_calc.py": b"# private test source\n"}
    failure = GitHubFailure(
        FailureEvidence("delivery", REPO, HEAD, 72, "pytest", "Private failure evidence"),
        files,
        {
            "repository": REPO, "repository_id": REPO_ID, "run_event": "push",
            "run_conclusion": "failure", "run_id": 72, "run_attempt": 1, "job_id": 54,
            "head_sha": HEAD, "tree_sha": BASE_TREE, "head_branch": "main",
            "workflow_path": profile.workflow_path, "workflow_sha256": profile.workflow_sha256,
            "pytest_failed_count": 1,
        },
    )
    candidate = {
        "patch": PATCH,
        "changed_paths": (PATH,),
        "rationale": "Private inference rationale",
        "producer": K2_MODEL,
    }
    repair = {
        "outcome": "verified",
        "model": K2_MODEL,
        "original_preserved": True,
        "ci_reproduced": True,
        "original_sha256": hashes(files),
        "ci_baseline_test_count": 3,
        "ci_baseline_failed_count": 1,
        "baseline": _validation(
            1, "FAILED tests/test_calc.py::test_total - private assertion\n"
            "1 failed, 2 passed in 0.02s",
        ),
        "attempts": [{
            "candidate": candidate,
            "candidate_sha256": hashes({**files, PATH: REPAIRED}),
            "validation": _validation(0, "3 passed in 0.02s"),
        }],
        "inference": [{"candidate": deepcopy(candidate)}],
    }
    runtime = {
        "artifact_sha256": K2_SHA256,
        "runtime_build": LLAMA_BUILD,
        "context_tokens": 8192,
        "reaped": True,
        "interruption": None,
    }
    return profile, failure, repair, runtime


def _entry(path, mode, kind, sha):
    return {"path": path, "mode": mode, "type": kind, "sha": sha}


def _git_blob(content):
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()


class GitHubFake:
    def __init__(self):
        self.refs = {"main": HEAD}
        self.base_branch = "main"
        self.expected_files = {PATH: REPAIRED}
        self.repo = {"id": REPO_ID, "full_name": REPO, "fork": False, "default_branch": "main"}
        self.commits = {HEAD: {"sha": HEAD, "tree": {"sha": BASE_TREE}}}
        entries = [
            _entry("src", "040000", "tree", "2" * 40),
            _entry(PATH, "100644", "blob", _git_blob(ORIGINAL)),
            _entry("tests", "040000", "tree", "3" * 40),
            _entry("tests/test_calc.py", "100644", "blob", "4" * 40),
        ]
        self.trees = {BASE_TREE: {"sha": BASE_TREE, "truncated": False, "tree": entries}}
        self.pulls = []
        self.calls = []
        self.move_before_call = None
        self.lose_branch_response = False
        self.lose_pull_response = False
        self.fail_pull_request = False
        self.corrupt_tree_path = None

    def repository(self):
        return self.repo

    def ref(self, branch):
        if self.calls and self.calls[-1] == self.move_before_call:
            self.refs[self.base_branch] = "f" * 40
        return self.refs.get(branch)

    def commit(self, sha):
        return self.commits[sha]

    def tree(self, sha):
        return self.trees[sha]

    def create_tree(self, base_tree, files):
        assert (base_tree, files) == (BASE_TREE, self.expected_files)
        self.calls.append("tree")
        tree = deepcopy(self.trees[base_tree])
        tree["sha"] = REPAIR_TREE
        for entry in tree["tree"]:
            path = entry["path"]
            if path in files:
                entry["sha"] = _git_blob(files[path])
            elif entry["type"] == "tree" and any(file.startswith(path + "/") for file in files):
                entry["sha"] = "5" * 40
        if self.corrupt_tree_path is not None:
            next(entry for entry in tree["tree"] if entry["path"] == self.corrupt_tree_path)[
                "sha"
            ] = "6" * 40
        self.trees[REPAIR_TREE] = tree
        return REPAIR_TREE

    def create_commit(self, tree, parent, message):
        self.calls.append("commit")
        self.commits[REPAIR_COMMIT] = {
            "sha": REPAIR_COMMIT, "tree": {"sha": tree}, "parents": [{"sha": parent}],
            "message": message,
        }
        return REPAIR_COMMIT

    def create_branch(self, branch, sha):
        assert branch == BRANCH and sha == REPAIR_COMMIT and branch not in self.refs
        self.calls.append("branch")
        self.refs[branch] = sha
        if self.lose_branch_response:
            raise GitHubError("timed out")

    def find_pulls(self, branch):
        assert branch == BRANCH
        return self.pulls[:]

    def create_pull(self, branch, base, title, body):
        assert (branch, base) == (BRANCH, self.base_branch)
        self.calls.append("pull")
        if self.fail_pull_request:
            raise GitHubError("request failed before creating a pull request")
        pull = {
            "number": 1, "state": "open", "title": title, "body": body,
            "head": {"ref": branch, "sha": self.refs[branch], "repo": self.repo},
            "base": {"ref": base, "sha": self.refs[base], "repo": self.repo},
        }
        self.pulls.append(pull)
        if self.lose_pull_response:
            raise GitHubError("timed out")
        return pull


@pytest.fixture
def workspace_handoff(handoff):
    profile, failure, repair, runtime = handoff
    removed = "src/obsolete/old.py"
    failure = replace(failure, files={**failure.files, removed: b"OLD = 1\n"})
    files = {key: content for key, content in failure.files.items() if key != removed}
    replacement = b"from helper import Adjustment\n\ndef total(value):\n    return value + 2\n"
    added = {
        "src/helper.py": b"class Adjustment:\n    amount = 2\n",
        "src/extra/feature.py": b"VALUE = 8\n",
        "src/extra/__init__.py": b"",
    }
    files.update({PATH: replacement, **added})
    policy = WorkspacePolicy(allow_create=True, allow_delete=True, max_changed=5)
    baseline = ValidationResult(duration_seconds=0.03, **repair["baseline"])
    result = ValidationResult(duration_seconds=0.04, **repair["attempts"][0]["validation"])
    fake = GitHubFake()
    original_tree = fake.trees[BASE_TREE]["tree"]
    original_tree.extend((
        _entry("src/obsolete", "040000", "tree", "7" * 40),
        _entry(removed, "100644", "blob", _git_blob(failure.files[removed])),
        _entry("README.md", "100644", "blob", "8" * 40),
    ))
    new_tree = [deepcopy(entry) for entry in original_tree if entry["path"] not in {
        removed, "src/obsolete", PATH,
    }]
    next(entry for entry in new_tree if entry["path"] == "src")["sha"] = "5" * 40
    new_tree.append(_entry("src/extra", "040000", "tree", "9" * 40))
    new_tree.extend(_entry(path, "100644", "blob", _git_blob(content))
                    for path, content in {PATH: replacement, **added}.items())
    fake.trees[REPAIR_TREE] = {"sha": REPAIR_TREE, "truncated": False, "tree": new_tree}

    def create_tree(base, changes, *, workspace_limit):
        assert base == BASE_TREE
        assert changes == {PATH: replacement, **added, removed: None} and workspace_limit == 5
        fake.calls.append("tree")
        return REPAIR_TREE

    fake.create_tree = create_tree
    return fake, profile, failure, files, baseline, result, runtime, policy


def _independent(result):
    return replace(result, stdout="private oracle result", metadata={
        **result.metadata, "independent_match": True, "oracle_sha256": ORACLE_SHA,
    })


def test_workspace_pre_checkpoint_eligibility_requires_uninterrupted_runtime(workspace_handoff):
    _, profile, failure, files, baseline, result, runtime, policy = workspace_handoff
    approved = eligible_workspace(
        profile, failure, files, baseline, result, runtime, HEAD,
        workspace_policy=policy, verified_sha256=hashes(files),
        independent=_independent(result), oracle_sha256=ORACLE_SHA,
    )
    assert len(approved.before_files.keys() | approved.after_files.keys()) == 5
    with pytest.raises(GitHubError, match="lacks a verified K2 session"):
        eligible_workspace(
            profile, failure, files, baseline, result,
            {**runtime, "interruption": "memory_pressure"}, HEAD,
            workspace_policy=policy, verified_sha256=hashes(files),
            independent=_independent(result), oracle_sha256=ORACLE_SHA,
        )


def test_workspace_publication_and_exact_checkpoint_replay(workspace_handoff, tmp_path):
    fake, profile, failure, files, baseline, result, runtime, policy = workspace_handoff
    report = {}
    publish_workspace(
        lambda: fake, profile, failure, files, baseline, result, runtime, HEAD, report,
        workspace_policy=policy, verified_sha256=hashes(files),
        independent=_independent(result), oracle_sha256=ORACLE_SHA,
    )
    assert report["status"] == "published"
    assert fake.calls == ["tree", "commit", "branch", "pull"]
    assert "workspace policy admitted source changes in 5 file(s)" in fake.pulls[0]["body"]
    assert "class Adjustment" not in fake.pulls[0]["body"]
    path = tmp_path / "checkpoint.json"
    tmp_path.chmod(0o700)
    save_workspace_checkpoint(
        path, failure.metadata, failure.files, files,
        {
            "passed": True, "exit_code": 0, "timed_out": False, "output_limited": False,
            "image_id": VALIDATOR_IMAGE, "cleanup_confirmed": True, "pytest_passed_count": 3,
        },
        workspace_policy=policy, oracle_sha256=ORACLE_SHA,
    )
    saved = load_workspace_checkpoint(
        path, failure.metadata, failure.files, workspace_policy=policy, oracle_sha256=ORACLE_SHA,
    )
    assert saved.delta_sha256 == report["patch_sha256"]
    replay = {}
    publish_workspace(
        lambda: fake, profile, failure, files, baseline, result, None, HEAD, replay,
        workspace_policy=policy, verified_sha256=hashes(files), checkpoint=saved,
        independent=_independent(result), oracle_sha256=ORACLE_SHA,
    )
    assert replay == {**report, "mutation_requests": 0}
    assert fake.calls == ["tree", "commit", "branch", "pull"]


@pytest.mark.parametrize(("defect", "calls"), [
    ("test_bytes", []), ("revision", []), ("no_runtime", []),
    ("protected_tree", ["tree"]), ("original_collision", []), ("unexpected_leaf", ["tree"]),
    ("missing_oracle_pass", []), ("wrong_oracle", []),
])
def test_workspace_handoff_and_tree_fail_before_branch_creation(workspace_handoff, defect, calls):
    fake, profile, failure, files, baseline, result, runtime, policy = workspace_handoff
    digest = hashes(files)
    independent, oracle_sha = _independent(result), ORACLE_SHA
    if defect == "test_bytes":
        files["tests/test_calc.py"] = b"# replaced\n"
        digest = hashes(files)
    elif defect == "revision":
        files[PATH] = b"x = 7\n"
    elif defect == "no_runtime":
        runtime = None
    elif defect == "protected_tree":
        test_dir = next(
            entry for entry in fake.trees[REPAIR_TREE]["tree"] if entry["path"] == "tests"
        )
        test_dir["sha"] = "1" * 40
    elif defect == "original_collision":
        fake.trees[BASE_TREE]["tree"].append(_entry("src/helper.py", "100644", "blob", "2" * 40))
    elif defect == "unexpected_leaf":
        fake.trees[REPAIR_TREE]["tree"].append(
            _entry("src/unexpected.py", "100644", "blob", "3" * 40)
        )
    elif defect == "missing_oracle_pass":
        independent = result
    else:
        oracle_sha = "b" * 64
    report = {}
    with pytest.raises(GitHubError):
        publish_workspace(
            lambda: fake, profile, failure, files, baseline, result, runtime, HEAD, report,
            workspace_policy=policy, verified_sha256=digest,
            independent=independent, oracle_sha256=oracle_sha,
        )
    assert report["status"] == "blocked"
    assert fake.calls == calls
    assert fake.refs == {"main": HEAD} and not fake.pulls


@pytest.mark.parametrize("lose_responses", [False, True])
def test_publishes_and_reuses_exact_verified_branch_and_pull(handoff, lose_responses):
    fake = GitHubFake()
    fake.lose_branch_response = fake.lose_pull_response = lose_responses
    report = {}

    publish_verified(lambda: fake, *handoff, HEAD, report)

    assert fake.calls == ["tree", "commit", "branch", "pull"]
    assert fake.refs == {"main": HEAD, BRANCH: REPAIR_COMMIT}
    assert report["status"] == "published"
    assert report["mutation_requests"] == 4
    assert report["branch_state"] == report["pull_request_state"] == "confirmed"
    assert report["pull_request_url"] == f"https://github.com/{REPO}/pull/1"
    body = fake.pulls[0]["body"]
    assert "1 failed, 2 passed" in body and "3 passed" in body and VALIDATOR_IMAGE in body
    assert report["patch_sha256"] in body and HEAD in body
    for secret in ("Private", "private", "return value", "assertion", "diff --git"):
        assert secret not in body and secret not in repr(report)

    repeat_report = {}
    publish_verified(lambda: fake, *handoff, HEAD, repeat_report)
    assert fake.calls == ["tree", "commit", "branch", "pull"]
    assert repeat_report == {**report, "mutation_requests": 0}


@pytest.mark.parametrize("invalid", [False, True])
def test_checkpoint_replay_uses_the_same_pr_and_requires_fresh_byte_agreement(handoff, invalid):
    profile, failure, repair, _ = handoff
    fake = GitHubFake()
    first = {}
    publish_verified(lambda: fake, *handoff, HEAD, first)
    candidate = PatchCandidate(**repair["attempts"][0]["candidate"])
    checkpoint = SavedCheckpoint(
        candidate=candidate,
        patch_sha256=first["patch_sha256"],
        candidate_sha256="0" * 64 if invalid else hashlib.sha256(REPAIRED).hexdigest(),
    )
    repair.update(
        model=None, inference=[], candidate_source="checkpoint", counters={"model_calls": 0},
    )
    factory = Mock(return_value=fake)
    replay = {}
    if invalid:
        with pytest.raises(GitHubError, match="reconstructed candidate differs"):
            publish_verified(
                factory, profile, failure, repair, None, HEAD, replay, checkpoint=checkpoint,
            )
        factory.assert_not_called()
    else:
        publish_verified(
            factory, profile, failure, repair, None, HEAD, replay, checkpoint=checkpoint,
        )
        assert replay == {**first, "mutation_requests": 0}
    assert fake.calls == ["tree", "commit", "branch", "pull"]


@pytest.mark.parametrize(
    "defect", ["failed", "hash", "wrong_head", "image", "count", "not_reaped", "policy"]
)
def test_ineligible_candidate_does_not_open_write_transport(handoff, defect):
    profile, failure, repair, runtime = handoff
    expected = HEAD
    if defect == "failed":
        repair["outcome"] = "exhausted"
    elif defect == "hash":
        repair["attempts"][0]["candidate_sha256"][PATH] = "9" * 64
    elif defect == "wrong_head":
        expected = "f" * 40
    elif defect == "image":
        repair["attempts"][0]["validation"]["metadata"]["image_id"] = "wrong"
    elif defect == "count":
        repair["attempts"][0]["validation"]["stdout"] = "2 passed in 0.02s"
    elif defect == "not_reaped":
        runtime["reaped"] = False
    else:
        candidate = repair["attempts"][0]["candidate"]
        candidate["patch"] = candidate["patch"].replace(
            "return value + 2", "return __import__('os').getpid()",
        )
        repair["inference"] = [{"candidate": candidate}]

    factory = Mock()
    report = {}
    with pytest.raises(GitHubError):
        publish_verified(factory, profile, failure, repair, runtime, expected, report)
    factory.assert_not_called()
    assert report["status"] == "blocked"


def test_wrong_repository_or_stale_base_has_no_mutations(handoff):
    wrong_repo = GitHubFake()
    wrong_repo.repo["id"] += 1
    stale_base = GitHubFake()
    stale_base.refs["main"] = "9" * 40

    for fake in (wrong_repo, stale_base):
        with pytest.raises(GitHubError):
            publish_verified(lambda selected=fake: selected, *handoff, HEAD, {})
        assert fake.calls == []


@pytest.mark.parametrize("last_mutation", ["commit", "branch", "pull"])
def test_rechecks_base_and_preserves_known_partial_state(handoff, last_mutation):
    fake = GitHubFake()
    fake.move_before_call = last_mutation
    report = {}
    with pytest.raises(GitHubError, match="base moved"):
        publish_verified(lambda: fake, *handoff, HEAD, report)
    if last_mutation == "commit":
        assert fake.calls == ["tree", "commit"]
        assert report["branch_state"] == "absent"
    elif last_mutation == "branch":
        assert fake.calls == ["tree", "commit", "branch"]
        assert report["branch_state"] == "confirmed"
        assert report["pull_request_state"] == "absent"
    else:
        assert fake.calls == ["tree", "commit", "branch", "pull"]
        assert report["branch_state"] == report["pull_request_state"] == "confirmed"
        assert report["pull_request_number"] == 1
    assert report["status"] == "blocked"


def test_corrupted_tree_cannot_reach_commit_or_branch_creation(handoff):
    fake = GitHubFake()
    fake.corrupt_tree_path = "tests/test_calc.py"

    with pytest.raises(GitHubError, match="outside the verified source edit"):
        publish_verified(lambda: fake, *handoff, HEAD, {})
    assert fake.calls == ["tree"]


@pytest.mark.parametrize("existing", ["closed", "retargeted"])
def test_conflicting_pull_and_branch_are_never_replaced(handoff, existing):
    fake = GitHubFake()
    publish_verified(lambda: fake, *handoff, HEAD, {})
    if existing == "closed":
        fake.pulls[0]["state"] = "closed"
        diagnostic = "closed or conflicts"
    else:
        fake.pulls[0]["base"]["ref"] = "maintenance"
        diagnostic = "head or base"

    with pytest.raises(GitHubError, match=diagnostic):
        publish_verified(lambda: fake, *handoff, HEAD, {})
    fake.commits[REPAIR_COMMIT]["message"] = "unrelated commit"

    with pytest.raises(GitHubError, match="conflicting commit"):
        publish_verified(lambda: fake, *handoff, HEAD, {})
    assert fake.calls == ["tree", "commit", "branch", "pull"]


def test_missing_pull_after_failed_post_retains_branch_without_retry(handoff):
    fake = GitHubFake()
    fake.fail_pull_request = True
    report = {}

    with pytest.raises(GitHubError, match="could not be confirmed"):
        publish_verified(lambda: fake, *handoff, HEAD, report)

    assert fake.calls == ["tree", "commit", "branch", "pull"]
    assert report["status"] == "blocked"
    assert report["branch_state"] == "confirmed" and report["pull_request_state"] == "requested"
    assert fake.refs == {"main": HEAD, BRANCH: REPAIR_COMMIT}


@pytest.fixture
def body_repair(handoff):
    profile, failure, repair, runtime = handoff
    files = {**failure.files, SECOND_PATH: SECOND_ORIGINAL}
    failure = replace(
        failure, files=files, metadata={**failure.metadata, "head_branch": EXPLICIT_BASE},
    )
    patch = "".join(
        line
        for path, content in BODY_REPAIRED.items()
        for line in unified_diff(
            files[path].decode().splitlines(keepends=True),
            content.decode().splitlines(keepends=True), fromfile=f"a/{path}", tofile=f"b/{path}",
        )
    )
    candidate = repair["attempts"][0]["candidate"]
    candidate.update(patch=patch, changed_paths=tuple(BODY_REPAIRED))
    repair["inference"][0]["candidate"] = deepcopy(candidate)
    repair["attempts"][0]["candidate_sha256"] = hashes({**files, **BODY_REPAIRED})
    repair["original_sha256"] = hashes(files)

    fake = GitHubFake()
    fake.refs.update(main="f" * 40, **{EXPLICIT_BASE: HEAD})
    fake.base_branch = EXPLICIT_BASE
    fake.expected_files = BODY_REPAIRED
    fake.trees[BASE_TREE]["tree"].extend([
        _entry("src/nested", "040000", "tree", "7" * 40),
        _entry(SECOND_PATH, "100644", "blob", _git_blob(SECOND_ORIGINAL)),
    ])
    return fake, profile, failure, repair, runtime


def test_authorized_multiple_files_publish_to_explicit_base_and_replay(body_repair):
    fake, profile, failure, repair, runtime = body_repair
    options = {"authorized_functions": BODY_SCOPE, "base_branch": EXPLICIT_BASE}
    report = {}
    publish_verified(lambda: fake, profile, failure, repair, runtime, HEAD, report, **options)
    assert report["status"] == "published" and report["mutation_requests"] == 4
    assert fake.refs == {"main": "f" * 40, EXPLICIT_BASE: HEAD, BRANCH: REPAIR_COMMIT}
    assert "authorized Python function-body edits in 2 files" in fake.pulls[0]["body"]

    candidate = PatchCandidate(**repair["attempts"][0]["candidate"])
    checkpoint = SavedCheckpoint(
        candidate, report["patch_sha256"], hashes(BODY_REPAIRED), BODY_SCOPE,
    )
    repair.update(
        model=None, inference=[], candidate_source="checkpoint", counters={"model_calls": 0},
    )
    repeated = {}
    publish_verified(
        lambda: fake, profile, failure, repair, None, HEAD, repeated,
        checkpoint=checkpoint, **options,
    )
    assert repeated == {**report, "mutation_requests": 0}

    wrong = replace(
        checkpoint, candidate_sha256={**checkpoint.content_digests, SECOND_PATH: "9" * 64},
    )
    factory = Mock(return_value=fake)
    with pytest.raises(GitHubError, match="reconstructed candidate differs"):
        publish_verified(
            factory, profile, failure, repair, None, HEAD, {},
            checkpoint=wrong, **options,
        )
    factory.assert_not_called()
    assert fake.calls == ["tree", "commit", "branch", "pull"]


def test_explicit_base_requires_exact_approved_run_branch(body_repair):
    fake, profile, failure, repair, runtime = body_repair
    factory = Mock(return_value=fake)
    with pytest.raises(GitHubError, match="authorized publication base"):
        publish_verified(
            factory, profile, failure, repair, runtime, HEAD, {},
            authorized_functions=BODY_SCOPE, base_branch="main",
        )
    factory.assert_not_called()
    with pytest.raises(GitHubError, match="default branch differs"):
        publish_verified(
            factory, profile, failure, repair, runtime, HEAD, {},
            authorized_functions=BODY_SCOPE,
        )
    assert fake.calls == []

    failure = replace(failure, metadata={**failure.metadata, "head_branch": "codex/repair-old"})
    factory.reset_mock()
    with pytest.raises(GitHubError, match="repair branches cannot serve"):
        publish_verified(
            factory, profile, failure, repair, runtime, HEAD, {},
            authorized_functions=BODY_SCOPE, base_branch="codex/repair-old",
        )
    factory.assert_not_called()


def test_forged_second_blob_cannot_reach_commit_or_ref_creation(body_repair):
    fake, profile, failure, repair, runtime = body_repair
    fake.corrupt_tree_path = SECOND_PATH
    with pytest.raises(GitHubError, match="outside the verified source edit"):
        publish_verified(
            lambda: fake, profile, failure, repair, runtime, HEAD, {},
            authorized_functions=BODY_SCOPE, base_branch=EXPLICIT_BASE,
        )
    assert fake.calls == ["tree"]
    assert fake.refs == {"main": "f" * 40, EXPLICIT_BASE: HEAD}
