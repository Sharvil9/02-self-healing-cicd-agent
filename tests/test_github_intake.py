"""Mocked external intake and report boundary checks."""

import json
from unittest.mock import Mock

import pytest

from self_healing_ci import github_intake
from self_healing_ci.ci_logs import pytest_failure_count, pytest_pass_count
from self_healing_ci.cli import main
from self_healing_ci.contracts import FailureEvidence
from self_healing_ci.github_gateway import GitHubFailure
from self_healing_ci.llama_model import K2_MODEL


def invoke(output, repository="example/sample"):
    return main(["repair-github", repository, "101", "--workflow-sha256", "a" * 64,
                 "--output", str(output)])


def test_pytest_projection_rejects_ambiguous_or_non_failure_summaries():
    failed = (
        "2026-11-27T01:02:03.1234567Z \x1b[31mFAILED "
        "tests/test_math.py::test_round - secret\x1b[0m\n"
        "2026-11-27T01:02:03.1234567Z ==== 1 failed, 2 passed in 0.02s ====\n"
    )
    assert pytest_failure_count(failed) == 1
    assert pytest_pass_count(failed) is None
    assert pytest_failure_count(failed + "1 failed in 0.01s\n") is None
    assert pytest_failure_count("ERROR collecting tests\n1 error in 0.01s\n") is None
    assert pytest_failure_count("1 failed in 0.01s") is None
    assert pytest_pass_count("= 2 passed in 0.01s =") == 2
    assert pytest_pass_count("= 1 passed, 1 skipped in 0.01s =") is None


def test_authorization_and_output_are_checked_before_network(monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY", "example/sample")
    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY_ID", "17")
    authorize = Mock()
    monkeypatch.setattr(github_intake.GitHubHTTP, "from_environment", authorize)
    report = tmp_path / "report.json"
    assert invoke(report, "example/elsewhere") == 2
    original = json.loads(report.read_text())
    assert original["outcome"] == "blocked" and original["stage"] == "github_intake"
    assert invoke(report) == 2
    assert json.loads(report.read_text()) == original
    invalid_head = tmp_path / "invalid-head.json"
    assert main([
        "publish-github", "example/sample", "101", "--workflow-sha256", "a" * 64,
        "--expected-head", "main", "--output", str(invalid_head),
    ]) == 2
    assert json.loads(invalid_head.read_text())["publication"]["status"] == "blocked"
    invalid_scope = tmp_path / "invalid-scope.json"
    assert main([
        "repair-github", "example/sample", "101", "--workflow-sha256", "a" * 64,
        "--allow-function", "tests/test_app.py:answer", "--output", str(invalid_scope),
    ]) == 2
    assert json.loads(invalid_scope.read_text())["stage"] == "github_intake"
    authorize.assert_not_called()


def test_workspace_oracle_scope_cannot_drift_before_inference_or_write(monkeypatch, tmp_path):
    from self_healing_ci import github_write_http, workspace_runner
    from self_healing_ci.candidate_workspace import WorkspacePolicy
    from self_healing_ci.engineering_session import EngineeringLimits, WorkspaceOptions

    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY", "example/sample")
    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY_ID", "17")
    head = "b" * 40
    evidence = FailureEvidence("run-101", "example/sample", head, 101, "pytest", "1 failed")
    metadata = dict.fromkeys(github_intake._PROVENANCE_FIELDS, 0)
    gateway = Mock()
    gateway.retrieve_workflow_failure.return_value = GitHubFailure(evidence, {}, metadata)
    monkeypatch.setattr(github_intake, "GitHubActionsGateway", Mock(return_value=gateway))
    monkeypatch.setattr(github_intake.GitHubHTTP, "from_environment", Mock())
    monkeypatch.setattr(workspace_runner, "engineering_oracle",
                        Mock(return_value=(Mock(), "f" * 64)))
    start, write = Mock(), Mock()
    monkeypatch.setattr(github_intake, "K2RepairSession", start)
    monkeypatch.setattr(github_write_http.GitHubWriteHTTP, "from_environment", write)
    options = WorkspaceOptions(
        WorkspacePolicy(), EngineeringLimits(), tmp_path / "private.json", "a" * 64,
    )
    output = tmp_path / "result.json"
    assert github_intake.repair_github(
        "example/sample", 101, workflow_path=".github/workflows/ci.yml", workflow_sha256="b" * 64,
        job_name="pytest", step_name="Run pytest", output=output,
        expected_head=head, workspace=options,
    ) == 2
    assert "oracle differs" in json.loads(output.read_text())["reason"]
    start.assert_not_called()
    write.assert_not_called()


@pytest.mark.parametrize("conflict", ["branch", "head", "workflow"])
def test_automatic_stale_selection_stops_before_constructing_k2(monkeypatch, tmp_path, conflict):
    from self_healing_ci import github_write_http

    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY", "example/sample")
    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY_ID", "17")
    head = "b" * 40
    evidence = FailureEvidence("run-101", "example/sample", head, 101, "pytest", "1 failed")
    metadata = dict.fromkeys(github_intake._PROVENANCE_FIELDS, 0)
    metadata.update(
        run_attempt=1, head_branch="different" if conflict == "branch" else "approved",
        workflow_id=18 if conflict == "workflow" else 19,
    )
    gateway = Mock()
    gateway.retrieve_workflow_failure.return_value = GitHubFailure(evidence, {}, metadata)
    monkeypatch.setattr(github_intake, "GitHubActionsGateway", Mock(return_value=gateway))
    monkeypatch.setattr(github_intake.GitHubHTTP, "from_environment", Mock())
    ref = Mock(return_value="c" * 40 if conflict == "head" else head)
    monkeypatch.setattr(github_write_http.GitHubWriteHTTP, "ref", ref)
    start = Mock()
    monkeypatch.setattr(github_intake, "K2RepairSession", start)
    assert github_intake.repair_github(
        "example/sample", 101, workflow_path=".github/workflows/ci.yml", workflow_sha256="b" * 64,
        job_name="pytest", step_name="Run pytest", output=tmp_path / "result.json",
        expected_head=head, expected_attempt=1, expected_run_head=head,
        expected_workflow_id=19, base_branch="approved",
    ) == 2
    start.assert_not_called()


@pytest.mark.parametrize("publication", [None, "published", "blocked", "body"])
def test_cli_routes_k2_repair_and_hides_sensitive_evidence(
    monkeypatch, tmp_path, capsys, publication
):
    from self_healing_ci import github_publish, github_write_http

    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY", "example/sample")
    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY_ID", "17")
    authorize = Mock(return_value=object())
    monkeypatch.setattr(github_intake.GitHubHTTP, "from_environment", authorize)

    evidence = FailureEvidence("run-101", "example/sample", "a" * 40, 101, "pytest", "count: 1")
    metadata = dict.fromkeys(github_intake._PROVENANCE_FIELDS, 0)
    metadata.update(repository="example/sample", run_id=101, run_attempt=1, pytest_failed_count=1)
    metadata["extra"] = "sensitive canary"
    source = {"src/app.py": b"def answer():\n    return 1\n"}
    failure = GitHubFailure(evidence, source, metadata)
    load = Mock(return_value=failure)
    gateway = Mock()
    gateway.retrieve_workflow_failure = load
    monkeypatch.setattr(github_intake, "GitHubActionsGateway", Mock(return_value=gateway))
    validation = dict(
        passed=True, exit_code=0, duration_seconds=0.1, timed_out=False,
        output_limited=False, stdout="sensitive canary\n1 passed in 0.01s",
        stderr="sensitive canary",
        metadata={"cleanup_confirmed": True, "extra": "sensitive canary"},
    )

    snapshots = []

    def loop(snapshot, model, **kwargs):
        snapshots.append(snapshot)
        assert (snapshot / "src/app.py").read_bytes() == source["src/app.py"]
        assert model.model == K2_MODEL and model.process is None
        assert kwargs["ci_failure"] == evidence and kwargs["expected_failed_count"] == 1
        assert kwargs["image"] == github_intake.VALIDATOR_IMAGE
        assert model.function_body is (publication == "body")
        if publication == "body":
            assert kwargs["authorized_functions"] == {"src/app.py": frozenset({"answer"})}
        return {
            "outcome": "verified", "original_preserved": True, "ci_reproduced": True,
            "ci_baseline_failed_count": 1, "counters": {"attempts": 1}, "duration_seconds": 0.2,
            "baseline": {**validation, "passed": False, "exit_code": 1},
            "attempts": [{
                "candidate": {"patch": "sensitive canary", "changed_paths": ["src/app.py"]},
                "validation": validation,
            }],
            "rejected_proposals": [],
            "inference": [{"duration_seconds": 0.2, "refusal": None,
                           "raw_response": "sensitive canary"}],
            "history": [{"to_state": "verified", "reason": "sensitive canary"}],
        }

    monkeypatch.setattr(github_intake, "repair_repository", loop)
    writer_auth = Mock(return_value=object())
    monkeypatch.setattr(github_write_http.GitHubWriteHTTP, "from_environment", writer_auth)

    def publish(
        open_http, profile, received, repair, runtime, expected_head, report, *, checkpoint,
        authorized_functions, base_branch,
    ):
        assert not snapshots[0].exists()
        assert received is failure and repair["outcome"] == "verified"
        assert checkpoint is None
        assert authorized_functions is base_branch is None
        assert expected_head == evidence.commit_sha and profile.repository_id == 17
        assert open_http() is writer_auth.return_value
        if publication == "blocked":
            raise github_intake.GitHubError("publication token was refused")
        report["status"] = "published"

    publisher = Mock(side_effect=publish)
    monkeypatch.setattr(github_publish, "publish_verified", publisher)
    output = tmp_path / "report.json"
    if publication is None:
        assert invoke(output) == 0
        publisher.assert_not_called()
        writer_auth.assert_not_called()
    elif publication == "body":
        assert main([
            "repair-github", "example/sample", "101", "--workflow-sha256", "a" * 64,
            "--allow-function", "src/app.py:answer", "--expected-attempt", "1",
            "--expected-run-head", evidence.commit_sha, "--output", str(output),
        ]) == 0
        failed_output = tmp_path / "wrong-attempt.json"
        assert main([
            "repair-github", "example/sample", "101", "--workflow-sha256", "a" * 64,
            "--allow-function", "src/app.py:answer", "--expected-attempt", "2",
            "--expected-run-head", evidence.commit_sha, "--output", str(failed_output),
        ]) == 2
        assert len(snapshots) == 1
        assert json.loads(failed_output.read_text())["stage"] == "github_intake"
        publisher.assert_not_called()
        writer_auth.assert_not_called()
    else:
        assert main([
            "publish-github", "example/sample", "101", "--workflow-sha256", "a" * 64,
            "--expected-head", evidence.commit_sha, "--output", str(output),
        ]) == (0 if publication == "published" else 2)
        publisher.assert_called_once()
        writer_auth.assert_called_once_with("example/sample", 17)
    assert "sensitive canary" not in output.read_text() + capsys.readouterr().out
    result = json.loads(output.read_text())
    assert result["github"]["run_id"] == 101 and result["outcome"] == "verified"
    if publication in {"published", "blocked"}:
        assert result["publication"]["status"] == publication
    if publication == "body":
        assert result["scope"] == "authorized_function_bodies"
    assert result["baseline"]["cleanup_confirmed"]
    assert result["failure_stage"] is None
    assert result["ci_reproduced"] is True and result["model"] == K2_MODEL
    assert result["attempts"][0]["validation"]["pytest_passed_count"] == 1
    assert result["attempts"][0]["changed_file_count"] == 1
    assert output.stat().st_mode & 0o777 == 0o600
    if publication == "body":
        assert authorize.call_count == load.call_count == 2
    else:
        authorize.assert_called_once_with(17)
        load.assert_called_once_with("example/sample", 101)
