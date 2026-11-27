"""Real execution checks. No mock may substitute for these acceptance tests."""

from __future__ import annotations

import os
import subprocess
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from self_healing_ci import sandbox
from self_healing_ci.ci_logs import pytest_failure_count, pytest_pass_count
from self_healing_ci.contracts import PatchCandidate
from self_healing_ci.isolation import NetworkMode, SandboxSpec, ValidationRequest
from self_healing_ci.repair import CI_PYTEST
from self_healing_ci.sandbox import DockerValidator, IsolationError

REAL = pytest.mark.skipif(
    os.environ.get("RUN_SANDBOX_TESTS") != "1",
    reason="set RUN_SANDBOX_TESTS=1 for real Docker enforcement checks",
)


def request(code: str, **limits) -> ValidationRequest:
    spec = replace(SandboxSpec(wall_timeout_seconds=8, cpu_timeout_seconds=3,
                              memory_limit_mb=128, max_output_bytes=8192), **limits)
    return ValidationRequest(
        "controlled-probe", PatchCandidate("no patch", (), "probe", "controller"),
        (("python", "-c", code),), spec,
    )


def test_deny_only_network_contract(tmp_path: Path) -> None:
    spec = SandboxSpec(network_mode=NetworkMode.ALLOWLIST, allowed_network_hosts=("example.com",))
    with pytest.raises(IsolationError, match="only network"):
        DockerValidator(tmp_path).validate(replace(request("pass"), sandbox=spec))


@pytest.mark.parametrize("flood", [True, False], ids=["output-cap", "unconfirmed-removal"])
def test_attach_pipes_are_closed_before_cleanup(tmp_path, monkeypatch, flood) -> None:
    payload = b"x" * 2049 if flood else b"passed\n"
    stdout_read, stdout_write = os.pipe()
    stderr_read, stderr_write = os.pipe()
    with os.fdopen(stdout_write, "wb") as writer:
        writer.write(payload)
    os.close(stderr_write)
    with os.fdopen(stdout_read, "rb") as stdout, os.fdopen(stderr_read, "rb") as stderr:
        attach = Mock(stdout=stdout, stderr=stderr)
        attach.poll.return_value = None if flood else 0
        attach.wait.return_value = -9 if flood else 0
        monkeypatch.setattr(sandbox.subprocess, "Popen", Mock(return_value=attach))
        monkeypatch.setattr(DockerValidator, "_verify_configuration", Mock())
        controls = []

        def control(*args):
            verb = args[0]
            controls.append(verb)
            if verb == "info":
                return "linux"
            if verb == "image":
                return "sha256:probe"
            if verb == "create":
                return ""
            if verb == "inspect":
                return (
                    '[{"State":{"Status":"exited","Running":false,'
                    '"ExitCode":0,"OOMKilled":false}}]'
                )
            if verb == "rm":
                assert args[1] == "--force"
                assert stdout.closed and stderr.closed
                assert attach.wait.called
                if flood:
                    attach.kill.assert_called_once()
                    return ""
                raise IsolationError("simulated Docker removal timeout")
            pytest.fail(f"unexpected Docker control operation: {verb}")

        monkeypatch.setattr(sandbox, "_docker", control)
        validator = DockerValidator(tmp_path)
        if flood:
            result = validator.validate(request("pass", max_output_bytes=2048))
            assert result.output_limited and not result.passed and result.exit_code == 125
            assert result.stdout.encode() == payload[:2048]
            assert result.metadata["cleanup_confirmed"] is True
            assert controls == ["info", "image", "create", "inspect", "rm"]
        else:
            with pytest.raises(IsolationError, match="cleanup unconfirmed"):
                validator.validate(request("pass"))
            assert controls == ["info", "image", "create", "inspect", "inspect", "rm"]


def assert_container_removed(container: str) -> None:
    result = subprocess.run(
        ["docker", "ps", "-aq", "--filter", f"name=^/{container}$"],
        check=True, capture_output=True, text=True, timeout=5,
    )
    assert not result.stdout.strip()


@REAL
def test_effective_network_filesystem_identity_and_secret_isolation(tmp_path, monkeypatch) -> None:
    (tmp_path / "marker.txt").write_text("immutable")
    monkeypatch.setenv("GITHUB_TOKEN", "controlled-secret-canary-never-forward")
    code = """
import json, os, pathlib, resource, socket
assert os.getuid() == 65532
assert "GITHUB_TOKEN" not in os.environ
assert not pathlib.Path("/Users/sharvil").exists()
assert not pathlib.Path("/var/run/docker.sock").exists()
for filename in ["/input/marker.txt", "/etc/forbidden"]:
    try:
        pathlib.Path(filename).write_text("overwrite")
    except OSError:
        pass
    else:
        raise AssertionError(filename + " was writable")
pathlib.Path("/tmp/scratch").write_text("allowed")
assert pathlib.Path("/sys/fs/cgroup/memory.max").read_text().strip() == str(128*1024*1024)
assert pathlib.Path("/sys/fs/cgroup/cpu.max").read_text().strip() == "100000 100000"
assert resource.getrlimit(resource.RLIMIT_CPU) == (3, 4)
try:
    socket.create_connection(("1.1.1.1", 443), timeout=0.2)
except OSError:
    pass
else:
    raise AssertionError("outbound network worked")
print("network, filesystem, identity, secret absence and kernel controls verified")
"""
    result = DockerValidator(tmp_path).validate(request(code))
    assert result.passed, result
    assert "verified" in result.stdout
    assert (tmp_path / "marker.txt").read_text() == "immutable"


@REAL
def test_memory_limit_kills_actual_allocation(tmp_path) -> None:
    result = DockerValidator(tmp_path).validate(
        request("blocks=[]\nwhile True: blocks.append(bytearray(16*1024*1024))")
    )
    assert not result.passed and result.exit_code == 137, result
    assert result.metadata["oom_killed"]


@REAL
def test_cpu_limit_kills_actual_busy_loop(tmp_path) -> None:
    result = DockerValidator(tmp_path).validate(
        request("while True: pass", cpu_timeout_seconds=1, wall_timeout_seconds=6)
    )
    assert not result.passed and result.exit_code in {137, 152}, result
    assert not result.timed_out


@REAL
def test_wall_limit_terminates_sleep_and_cleans_container(tmp_path) -> None:
    result = DockerValidator(tmp_path).validate(
        request("import time; time.sleep(60)", wall_timeout_seconds=1)
    )
    assert not result.passed and result.timed_out and result.exit_code == 124, result
    assert result.duration_seconds < 8
    assert_container_removed(result.metadata["container"])


@REAL
def test_output_cap_terminates_stream(tmp_path) -> None:
    result = DockerValidator(tmp_path).validate(
        request("while True: print('x'*1000)", max_output_bytes=2048)
    )
    assert not result.passed and result.output_limited and result.exit_code == 125, result
    assert len(result.stdout.encode()) + len(result.stderr.encode()) <= 2048
    assert_container_removed(result.metadata["container"])


@REAL
def test_runtime_repository_mutation_is_rejected(tmp_path) -> None:
    (tmp_path / "test.txt").write_text("original")
    result = DockerValidator(tmp_path).validate(
        request("from pathlib import Path; Path('test.txt').write_text('changed')")
    )
    assert not result.passed and result.exit_code == 120, result
    assert (tmp_path / "test.txt").read_text() == "original"


@REAL
def test_missing_image_fails_closed(tmp_path) -> None:
    with pytest.raises(IsolationError, match="image"):
        validator = DockerValidator(tmp_path, image="self-healing-ci-nonexistent:never")
        validator.validate(request("pass"))


@REAL
@pytest.mark.parametrize("expected", [1, 2])
def test_manual_ci_pytest_profile_uses_staged_code_without_app_settings(
    tmp_path, monkeypatch, expected
) -> None:
    monkeypatch.setenv("GITHUB_APP_PRIVATE_KEY_PATH", "/unused/local-key-canary.pem")
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "src" / "answer.py").write_text("def answer():\n    return 2\n")
    (tmp_path / "tests" / "test_answer.py").write_text(
        "import os\nfrom answer import answer\n\n"
        "def test_app_settings_are_absent():\n"
        "    assert 'GITHUB_APP_PRIVATE_KEY_PATH' not in os.environ\n\n"
        "def test_answer():\n"
        f"    assert answer() == {expected}\n"
    )
    result = DockerValidator(tmp_path).validate(replace(request("pass"), commands=(CI_PYTEST,)))
    if expected == 1:
        assert result.exit_code == 1 and pytest_failure_count(result.stdout) == 1, result
    else:
        assert result.passed and pytest_pass_count(result.stdout) == 2, result
    assert result.metadata["cleanup_confirmed"]
    assert_container_removed(result.metadata["container"])
