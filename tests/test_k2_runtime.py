import hashlib
import json
import subprocess
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from self_healing_ci import k2_runtime as runtime
from self_healing_ci.contracts import FailureEvidence
from self_healing_ci.llama_model import LlamaInfrastructureError


@pytest.fixture
def installed(tmp_path, monkeypatch):
    server = tmp_path / "llama-server"
    server.touch()
    artifact = tmp_path / "model.gguf"
    artifact.write_bytes(b"model test")
    monkeypatch.setattr(runtime, "K2_BYTES", artifact.stat().st_size)
    monkeypatch.setattr(runtime, "K2_SHA256", hashlib.sha256(artifact.read_bytes()).hexdigest())
    monkeypatch.setattr(runtime, "_pressure", lambda: 1)
    version = Mock(return_value=SimpleNamespace(stdout="", stderr=runtime.LLAMA_VERSION + "\n"))
    monkeypatch.setattr(runtime.subprocess, "run", version)
    process = Mock()
    process.poll.return_value = None
    launch = Mock(return_value=process)
    monkeypatch.setattr(runtime.subprocess, "Popen", launch)
    monkeypatch.setattr(runtime, "_ready", lambda *_: True)
    return server, artifact, version, launch, process


@pytest.mark.parametrize("function_body", [False, True])
def test_lazily_starts_pinned_offline_runtime_escalates_and_reaps(
    installed, monkeypatch, function_body,
):
    server, artifact, _, launch, process = installed
    backend = Mock()
    adapter = Mock(return_value=backend)
    monkeypatch.setattr(runtime, "LlamaCppBackend", adapter)
    failure = FailureEvidence("run", "repo", "head", 1, "pytest", "1 failed")
    with ExitStack() as resources:
        options = {"function_body": True} if function_body else {}
        session = runtime.K2RepairSession(resources, server, artifact, **options)
        launch.assert_not_called()
        session.repair(failure, {"src/app.py": "return 1"})
        session.repair(failure, {"src/app.py": "return 1"}, feedback="Isolated assertion failed")
        launch.assert_called_once()
        command = launch.call_args.args[0]
        assert command[command.index("--ctx-size") + 1] == "8192"
        assert command[command.index("--host") + 1] == "127.0.0.1"
        assert "--offline" in command and "--no-context-shift" in command
        assert launch.call_args.kwargs["env"] == {}
        assert [c.kwargs["reasoning_effort"] for c in adapter.call_args_list] == ["low", "medium"]
        assert [c.kwargs["timeout_seconds"] for c in adapter.call_args_list] == [240, 360]
        assert [c.kwargs["body_edits"] for c in adapter.call_args_list] == [function_body] * 2
        assert session.key not in repr(session.metadata)
    process.terminate.assert_called_once()
    process.wait.assert_called_once_with(timeout=5)
    assert session.metadata["reaped"] is True


@pytest.mark.parametrize("cause", ["build", "digest", "pressure"])
def test_runtime_preflight_blocks_unapproved_load(installed, monkeypatch, cause):
    server, artifact, version, launch, _ = installed
    if cause == "build":
        version.return_value.stderr = "version: different build\n"
    elif cause == "digest":
        artifact.write_bytes(b"wrong test")
    else:
        monkeypatch.setattr(runtime, "_pressure", lambda: 2)
    with ExitStack() as resources, pytest.raises(LlamaInfrastructureError):
        runtime.K2RepairSession(resources, server, artifact)._start()
    launch.assert_not_called()


def test_memory_guard_cancels_owned_process_before_use(installed, monkeypatch):
    server, artifact, _, _, process = installed
    monkeypatch.setattr(runtime, "_pressure", Mock(side_effect=[1, 4]))
    monkeypatch.setattr(runtime, "_ready", lambda *_: False)
    with ExitStack() as resources:
        session = runtime.K2RepairSession(resources, server, artifact)
        with pytest.raises(LlamaInfrastructureError, match="memory_pressure"):
            session._start()
    process.kill.assert_called_once()
    assert session.metadata["interruption"] == "memory_pressure"


@pytest.mark.parametrize("layers", [0, 16])
def test_workspace_profile_bounds_cache_and_retains_the_pressure_monitor(installed, layers):
    server, artifact, _, launch, _ = installed
    with ExitStack() as resources:
        session = runtime.K2RepairSession(
            resources, server, artifact, context=4096, workspace_profile=True, gpu_layers=layers,
        )
        session._start()
        args = launch.call_args.args[0]
        for option, value in {
            "--gpu-layers": str(layers), "--cache-ram": "0",
            "--ctx-checkpoints": "0", "--ubatch-size": "32",
        }.items():
            assert args[args.index(option) + 1] == value
        assert ("--device" in args) is (layers == 0)
        assert "--no-kv-offload" in args and "--no-repack" in args
        assert "--no-slots" in args and "--no-cache-idle-slots" in args
        assert session.monitor.is_alive()
    assert session.metadata["reaped"] is True
    assert session.metadata["offloaded_layers"] == layers
    assert sum(session.metadata["memory_pressure_samples"].values()) >= 1


def test_prefix_reuse_is_scoped_to_one_workspace_slot(installed, monkeypatch):
    server, artifact, _, _, _ = installed
    backend = Mock()
    backend.request.return_value = ("{}", 0.1)
    monkeypatch.setattr(runtime, "LlamaCppBackend", Mock(return_value=backend))
    original = {"messages": [], "max_tokens": 50, "cache_prompt": False}
    for workspace in (False, True):
        with ExitStack() as resources:
            session = runtime.K2RepairSession(
                resources, server, artifact, context=4096, workspace_profile=workspace,
            )
            session.investigate(original, 320)
        body, timeout = backend.request.call_args.args
        request = json.loads(body)
        if workspace:
            assert request == original | {
                "cache_prompt": True, "id_slot": 0, "n_cache_reuse": 0,
                "reasoning_format": "deepseek", "chat_template_kwargs": {"reasoning_effort": "low"},
                "temperature": 0.2, "seed": 208,
            }
            assert session.metadata["session_prefix_reuse"] is True and timeout == 300
        else:
            assert request == original and timeout == 180
        assert session.metadata["reaped"] is True


@pytest.mark.parametrize("context", [4096, 16384])
def test_verified_context_override_is_used(installed, context):
    server, artifact, _, launch, _ = installed
    with ExitStack() as resources:
        session = runtime.K2RepairSession(resources, server, artifact, context=context)
        session._start()
        args = launch.call_args.args[0]
        assert args[args.index("--ctx-size") + 1] == str(context)
        assert session.metadata["context_tokens"] == context
        with pytest.raises(ValueError, match="verified K2 context"):
            runtime.K2RepairSession(resources, server, artifact, context=32768)


def test_reaping_kills_stalled_llama_process(installed):
    server, artifact, _, _, process = installed
    process.wait.side_effect = [subprocess.TimeoutExpired("llama-server", 5), 0]
    with ExitStack() as resources:
        runtime.K2RepairSession(resources, server, artifact)._start()
    process.kill.assert_called_once()
