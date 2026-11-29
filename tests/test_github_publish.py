import hashlib
from copy import deepcopy
from unittest.mock import Mock

import pytest

from self_healing_ci.contracts import FailureEvidence, PatchCandidate
from self_healing_ci.github_checkpoint import SavedCheckpoint
from self_healing_ci.github_gateway import GitHubFailure, GitHubProfile
from self_healing_ci.github_http import GitHubError
from self_healing_ci.github_intake import VALIDATOR_IMAGE
from self_healing_ci.github_publish import publish_verified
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
        self.corrupt_tree = False

    def repository(self):
        return self.repo

    def ref(self, branch):
        if self.calls and self.calls[-1] == self.move_before_call:
            self.refs["main"] = "f" * 40
        return self.refs.get(branch)

    def commit(self, sha):
        return self.commits[sha]

    def tree(self, sha):
        return self.trees[sha]

    def create_tree(self, base_tree, path, content):
        assert (base_tree, path, content) == (BASE_TREE, PATH, REPAIRED)
        self.calls.append("tree")
        tree = deepcopy(self.trees[base_tree])
        tree["sha"] = REPAIR_TREE
        tree["tree"][0]["sha"] = "5" * 40
        tree["tree"][1]["sha"] = _git_blob(content)
        if self.corrupt_tree:
            tree["tree"][3]["sha"] = "6" * 40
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
        assert (branch, base) == (BRANCH, "main")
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
    fake.corrupt_tree = True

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
