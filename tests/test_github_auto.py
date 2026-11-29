from unittest.mock import Mock

import pytest

from self_healing_ci import github_auto
from self_healing_ci.cli import main
from self_healing_ci.github_discovery import DiscoveredFailure


@pytest.fixture
def invocation(monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY", "example/python")
    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY_ID", "42")
    state = tmp_path / "failures.sqlite"
    tmp_path.chmod(0o700)
    command = [
        "auto-github", "example/python", "44", "--workflow-sha256", "b" * 64,
        "--state-file", str(state), "--base-branch", "approved", "--allow-function", "src/a.py:foo",
    ]
    auth = Mock()
    discover = Mock(return_value=(DiscoveredFailure(43, 2, "a" * 40),))
    monkeypatch.setattr(github_auto.GitHubHTTP, "from_environment", auth)
    monkeypatch.setattr(github_auto, "discover_failures", discover)
    return command, auth, discover


def test_selects_queued_failure_once_without_a_supplied_run_id(invocation, monkeypatch):
    command, _, discover = invocation
    operation = Mock(return_value=0)
    monkeypatch.setattr(github_auto, "repair_github", operation)
    assert main(command) == main(command) == 0
    operation.assert_called_once()
    assert operation.call_args.args == ("example/python", 43)
    options = operation.call_args.kwargs
    assert options["expected_head"] == options["expected_run_head"] == "a" * 40
    assert options["expected_attempt"] == 2 and options["expected_workflow_id"] == 44
    assert options["base_branch"] == "approved"
    assert options["save_candidate"].name.endswith("-43-2.candidate.json")
    assert all(call.kwargs == {"base_branch": "approved"} for call in discover.call_args_list)


@pytest.mark.parametrize("interrupted", [True, False])
def test_recovers_saved_candidate_after_interrupt_or_partial_publication(
    invocation, monkeypatch, interrupted,
):
    command, _, discover = invocation

    def fail_after_checkpoint(*args, **options):
        options["save_candidate"].touch(mode=0o600)
        if interrupted:
            raise KeyboardInterrupt
        return 2

    operation = Mock()
    operation.side_effect = lambda *a, **kw: (
        fail_after_checkpoint(*a, **kw) if operation.call_count == 1 else 0
    )
    monkeypatch.setattr(github_auto, "repair_github", operation)
    assert main(command) == (130 if interrupted else 2)
    assert main(command) == 0
    options = operation.call_args.kwargs
    assert options["save_candidate"] is None
    assert options["resume_candidate"].exists()
    assert options["output"].name.endswith(".try-2.json")
    discover.assert_called_once()


def test_recovery_cannot_start_more_inference_without_a_checkpoint(invocation, monkeypatch):
    command, _, _ = invocation
    operation = Mock(side_effect=KeyboardInterrupt)
    monkeypatch.setattr(github_auto, "repair_github", operation)
    assert main(command) == 130
    assert main(command) == 2
    operation.assert_called_once()


def test_refuses_agent_generated_base_before_network(invocation):
    command, auth, _ = invocation
    command[command.index("approved")] = "codex/repair-1-aaaaaaaaaaaa"
    assert main(command) == 2
    auth.assert_not_called()
