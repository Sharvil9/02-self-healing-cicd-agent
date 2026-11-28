"""Mocked external intake and report boundary checks."""

import json
from unittest.mock import Mock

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
    authorize.assert_not_called()


def test_cli_routes_k2_repair_and_hides_sensitive_evidence(
    monkeypatch, tmp_path, capsys
):
    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY", "example/sample")
    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY_ID", "17")
    authorize = Mock(return_value=object())
    monkeypatch.setattr(github_intake.GitHubHTTP, "from_environment", authorize)

    evidence = FailureEvidence("run-101", "example/sample", "a" * 40, 101, "pytest", "count: 1")
    metadata = dict.fromkeys(github_intake._PROVENANCE_FIELDS, 0)
    metadata.update(repository="example/sample", run_id=101, pytest_failed_count=1)
    metadata["extra"] = "sensitive canary"
    source = {"src/app.py": b"def answer():\n    return 1\n"}
    load = Mock(return_value=GitHubFailure(evidence, source, metadata))
    gateway = Mock()
    gateway.retrieve_workflow_failure = load
    monkeypatch.setattr(github_intake, "GitHubActionsGateway", Mock(return_value=gateway))
    validation = dict(
        passed=True, exit_code=0, duration_seconds=0.1, timed_out=False,
        output_limited=False, stdout="sensitive canary\n1 passed in 0.01s",
        stderr="sensitive canary",
        metadata={"cleanup_confirmed": True, "extra": "sensitive canary"},
    )

    def loop(snapshot, model, **kwargs):
        assert (snapshot / "src/app.py").read_bytes() == source["src/app.py"]
        assert model.model == K2_MODEL and model.process is None
        assert kwargs["ci_failure"] == evidence and kwargs["expected_failed_count"] == 1
        assert kwargs["image"] == github_intake.VALIDATOR_IMAGE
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
    output = tmp_path / "report.json"
    assert invoke(output) == 0
    assert "sensitive canary" not in output.read_text() + capsys.readouterr().out
    result = json.loads(output.read_text())
    assert result["github"]["run_id"] == 101 and result["outcome"] == "verified"
    assert result["baseline"]["cleanup_confirmed"]
    assert result["failure_stage"] is None
    assert result["ci_reproduced"] is True and result["model"] == K2_MODEL
    assert result["attempts"][0]["validation"]["pytest_passed_count"] == 1
    assert result["attempts"][0]["changed_file_count"] == 1
    assert output.stat().st_mode & 0o777 == 0o600
    authorize.assert_called_once_with(17)
    load.assert_called_once_with("example/sample", 101)
