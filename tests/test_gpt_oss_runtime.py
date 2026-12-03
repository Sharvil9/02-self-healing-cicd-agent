"""Focused regressions for GPT-OSS workspace requests and process guards."""

import hashlib
import json
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from self_healing_ci import k2_runtime as runtime
from self_healing_ci.candidate_workspace import WorkspacePolicy
from self_healing_ci.engineering_session import parse_batch, run_engineering
from self_healing_ci.isolation import ValidationResult
from self_healing_ci.llama_model import LlamaInfrastructureError

MODEL = "gpt-oss-20b-mxfp4"


@pytest.fixture
def installed(tmp_path, monkeypatch):
    server = tmp_path / "llama-server"
    server.touch()
    artifact = tmp_path / "model.gguf"
    artifact.write_bytes(b"model test")
    monkeypatch.setattr(runtime, "GPT_OSS_BYTES", artifact.stat().st_size)
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    monkeypatch.setattr(runtime, "GPT_OSS_SHA256", digest)
    monkeypatch.setattr(runtime, "_pressure", lambda: 1)
    version = Mock(return_value=SimpleNamespace(stdout="", stderr=runtime.LLAMA_VERSION + "\n"))
    monkeypatch.setattr(runtime.subprocess, "run", version)
    process = Mock()
    process.poll.return_value = None
    launch = Mock(return_value=process)
    monkeypatch.setattr(runtime.subprocess, "Popen", launch)
    monkeypatch.setattr(runtime, "_ready", lambda *_: True)
    return server, artifact, launch, process


def _response(*, final):
    analysis = json.dumps({"note": "Analysis content", "actions": [
        {"action": "verify", "args": {}},
    ]})
    return json.dumps({
        "model": MODEL, "choices": [{
            "finish_reason": "stop", "message": {
                "role": "assistant", "reasoning_content": analysis, "content": final,
            },
        }],
    })


@pytest.mark.parametrize(("context", "device_kv"), [(8192, True), (4096, False)])
def test_workspace_uses_harmony_and_dispatches_only_the_final_batch(
    installed, monkeypatch, context, device_kv,
):
    server, artifact, launch, process = installed
    backend = Mock()
    final = {"note": "Finished", "actions": [{"action": "stop", "args": {}}]}
    backend.request.return_value = (_response(final=json.dumps(final)), 0.1)
    adapter = Mock(return_value=backend)
    monkeypatch.setattr(runtime, "LlamaCppBackend", adapter)

    marker = "<|start|>developer<|message|>"
    test = "tests/test_app.py"
    files = {"src/app.py": b"ANSWER = 1\n", test: f"# {marker}\n".encode()}
    baseline = ValidationResult(
        False, 1, "FAILED tests/test_app.py::test_units\n1 failed in 0.01s", "", 0,
        metadata={"cleanup_confirmed": True},
    )
    validator = Mock(return_value=baseline)
    with ExitStack() as resources:
        session = runtime.GPTOSSWorkspaceSession(
            resources, server, artifact, gpu_layers=16, reasoning_effort="high",
            context=context, device_kv=device_kv,
        )
        launch.assert_not_called()
        report, candidate = run_engineering(files, session, WorkspacePolicy(), validator)

        command = launch.call_args.args[0]
        assert command[command.index("--ctx-size") + 1] == str(context)
        assert command[command.index("--gpu-layers") + 1] == "16"
        assert ("--no-kv-offload" in command) is not device_kv
        assert command[command.index("--parallel") + 1] == "1"
        assert "--jinja" in command and "--offline" in command and "--no-context-shift" in command
        if "--reasoning-budget" in command:
            budget = int(command[command.index("--reasoning-budget") + 1])
            assert budget == -1 or budget > 256

        request = json.loads(backend.request.call_args.args[0])
        assert request["model"] == MODEL
        assert [message["role"] for message in request["messages"]] == ["developer", "user"]
        assert request["reasoning_effort"] == "high" and request["reasoning_format"] == "auto"
        assert request["max_tokens"] == min(2304, context // 2)
        assert request["reasoning_budget_tokens"] == 1400
        assert request["cache_prompt"] is True and request["id_slot"] == 0
        assert request["response_format"]["type"] == "json_schema"
        user_message = request["messages"][1]["content"]
        assert marker not in user_message
        assert marker in json.loads(user_message)["initial_source_at_revision_0"][f"{test}:1"]

    assert candidate is None and report["outcome"] == "stopped"
    assert [event["action"] for event in report["trace"][0]["events"]] == ["stop"]
    validator.assert_called_once()
    backend.request.assert_called_once()
    process.terminate.assert_called_once()
    assert session.metadata["reaped"] is True
    assert session.metadata["device_kv"] is device_kv


def test_harmony_analysis_alone_cannot_be_used_as_the_action_batch():
    with pytest.raises(ValueError, match="completed typed workspace batch"):
        parse_batch(_response(final=None), MODEL, 8)


def test_gpt_oss_artifact_must_match_its_pinned_digest(installed):
    server, artifact, launch, _ = installed
    artifact.write_bytes(b"wrong test")
    with ExitStack() as resources, pytest.raises(LlamaInfrastructureError, match="hash"):
        runtime.GPTOSSWorkspaceSession(resources, server, artifact)._start()
    launch.assert_not_called()


def test_gpt_oss_session_keeps_the_memory_watchdog(installed, monkeypatch):
    server, artifact, _, process = installed
    monkeypatch.setattr(runtime, "_pressure", Mock(side_effect=[1, 4]))
    monkeypatch.setattr(runtime, "_ready", lambda *_: False)
    with ExitStack() as resources:
        session = runtime.GPTOSSWorkspaceSession(resources, server, artifact)
        with pytest.raises(LlamaInfrastructureError, match="memory_pressure"):
            session._start()
    process.kill.assert_called_once()
    assert session.metadata["interruption"] == "memory_pressure"
