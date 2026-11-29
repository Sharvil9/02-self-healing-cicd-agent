import json
from unittest.mock import Mock

from self_healing_ci import github_watch
from self_healing_ci.cli import main
from self_healing_ci.github_discovery import DiscoveredFailure


def test_watch_recovers_queued_detection_after_interrupt(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY", "example/python")
    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY_ID", "42")
    connect = Mock()
    monkeypatch.setattr(github_watch.GitHubHTTP, "from_environment", connect)
    discover = Mock(return_value=(DiscoveredFailure(43, 2, "a" * 40),))
    monkeypatch.setattr(github_watch, "discover_failures", discover)
    sleep = Mock(side_effect=KeyboardInterrupt)
    monkeypatch.setattr(github_watch.time, "sleep", sleep)
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    command = [
        "watch-github", "example/python", "44", "--workflow-sha256", "b" * 64,
        "--state-file", str(private / "queue.sqlite"),
    ]
    assert main([*command, "--scans", "2"]) == 130
    first = json.loads(capsys.readouterr().out)
    assert first["new_failures"] == first["pending_failures"]
    assert first["pending_failures"] == [{"run_id": 43, "run_attempt": 2, "head_sha": "a" * 40}]
    sleep.assert_called_once_with(10)

    assert main(command) == 0
    reopened = json.loads(capsys.readouterr().out)
    assert reopened["new_failures"] == []
    assert reopened["pending_failures"] == first["pending_failures"]
    assert connect.call_count == discover.call_count == 2


def test_watch_rejects_out_of_scope_repository_before_api(monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY", "example/python")
    monkeypatch.setenv("GITHUB_APP_ALLOWED_REPOSITORY_ID", "42")
    connect = Mock()
    monkeypatch.setattr(github_watch.GitHubHTTP, "from_environment", connect)
    assert main([
        "watch-github", "example/other", "44", "--workflow-sha256", "b" * 64,
        "--state-file", str(tmp_path / "queue.sqlite"),
    ]) == 2
    connect.assert_not_called()
