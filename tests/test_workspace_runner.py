import json
from unittest.mock import Mock

import pytest

from self_healing_ci import workspace_runner
from self_healing_ci.isolation import ValidationResult


def _oracle_file(tmp_path):
    directory = tmp_path / "private"
    directory.mkdir(mode=0o700)
    path = directory / "oracle.json"
    path.write_text(json.dumps({"program": "print('observed')", "expected": {"match": True}}))
    path.chmod(0o600)
    return path


def test_oracle_compares_off_container_and_hides_observed_value(monkeypatch, tmp_path):
    path = _oracle_file(tmp_path)
    validate = Mock(side_effect=[
        ValidationResult(True, 0, '{"match":1}', "hidden details", 0),
        ValidationResult(True, 0, '{"match":true}', "hidden details", 0),
    ])
    monkeypatch.setattr(workspace_runner, "_validate_snapshot", validate)
    oracle, digest = workspace_runner.engineering_oracle("head", path)
    files = {"src/app.py": b"def f():\n    pass\n"}
    red = oracle(files, 120)
    green = oracle(files, 120)
    assert (red.passed, red.exit_code, red.stdout, red.stderr) == (False, 1, "", "")
    assert (green.passed, green.exit_code, green.stdout, green.stderr) == (True, 0, "", "")
    assert len(digest) == 64
    files_arg, revision, command, remaining = validate.call_args.args
    assert (files_arg, revision, remaining) == (files, "head", 120)
    assert "print('observed')" in command[-1] and "match" not in command[-1]


def test_oracle_rejects_nonprivate_file(tmp_path):
    path = _oracle_file(tmp_path)
    path.chmod(0o640)
    with pytest.raises(ValueError, match="owner-only"):
        workspace_runner.engineering_oracle("head", path)


def test_diagnostic_dispatch_only_selects_known_test_file(monkeypatch):
    run = Mock()
    monkeypatch.setattr(workspace_runner, "_validate_snapshot", run)
    verifier = workspace_runner.engineering_verifier("head")
    files = {"src/app.py": b"pass\n", "tests/test_case.py": b"pass\n"}
    for path in ("src/app.py", "tests/../src/app.py", "tests/missing.py"):
        with pytest.raises(ValueError, match="canonical test file"):
            verifier(files, path, 120)
    run.assert_not_called()
    verifier(files, "tests/test_case.py", 120)
    selected = run.call_args.args[2]
    assert selected[:-1] == workspace_runner.CI_PYTEST[:-1]
    assert "'tests/test_case.py'" in selected[-1]
