"""Deterministic llama.cpp response and transport contract checks."""

from __future__ import annotations

import json
import subprocess
from unittest.mock import Mock

import pytest

from self_healing_ci.contracts import FailureEvidence
from self_healing_ci.llama_model import (
    K2_MODEL,
    MUSE_MODEL,
    LlamaCppBackend,
    LlamaInfrastructureError,
    LlamaMalformedResponse,
    LlamaTruncatedResponse,
    parse_llama_response,
)
from self_healing_ci.model import MAX_RESPONSE_BYTES, ModelError

SOURCES = {"src/app.py": "def value():\n    return 2\n"}
EVIDENCE = FailureEvidence("delivery", "fixture", "a" * 40, None, "pytest -q", "assert 2 == 1")
FINAL = {
    "diagnosis": "An off-by-one in value() explains the observed result.",
    "rationale": "Return the required value while preserving the rest of the function.",
    "edits": [{"path": "src/app.py", "expected": "2", "replacement": "1"}],
    "refusal": None,
}


def envelope(
    *, content: str | None = json.dumps(FINAL), reason: str = "stop",
    model: str = MUSE_MODEL, **message,
):
    return json.dumps({
        "model": model,
        "choices": [{
            "finish_reason": reason,
            "message": {"role": "assistant", "content": content, **message},
        }],
        "usage": {"prompt_tokens": 150, "completion_tokens": 40},
        "timings": {"prompt_per_second": 50.0, "predicted_per_second": 4.5},
    })


def test_complete_final_answer_generates_a_canonical_exact_replacement():
    raw = envelope(reasoning_content="private workspace, never a proposal")
    result = parse_llama_response(raw, sources=SOURCES)
    assert result.raw_response == raw
    assert result.diagnosis.producer == MUSE_MODEL
    assert result.metadata["confidence_supplied"] is False
    assert result.metadata["timings"]["predicted_per_second"] == 4.5
    assert result.metadata["usage"]["completion_tokens"] == 40
    assert result.candidate is not None
    assert result.candidate.changed_paths == ("src/app.py",)
    assert "+    return 1\n" in result.candidate.patch


def test_explicit_refusal_does_not_admit_a_proposal_from_reasoning():
    final = json.dumps({**FINAL, "edits": [], "refusal": "No safe edit is available."})
    result = parse_llama_response(
        envelope(content=final, reasoning_content=json.dumps(FINAL)), sources=SOURCES
    )
    assert result.refusal == "No safe edit is available."
    assert result.candidate is None


@pytest.mark.parametrize("raw", [
    envelope(content=None, reasoning_content=json.dumps(FINAL)),
    envelope(content='{"diagnosis": "first", "diagnosis": "second"}'),
    envelope(tool_calls=[{"id": "ignored", "function": {"name": "read_file"}}]),
    envelope(function_call={"name": "read_file"}),
    envelope(reason="content_filter"),
    envelope(content=json.dumps({**FINAL, "refusal": "Must not edit"})),
    envelope(content=json.dumps({**FINAL, "edits": []})),
    envelope().replace(MUSE_MODEL, "other-model"),
])
def test_malformed_output_cannot_supply_a_candidate(raw):
    with pytest.raises(LlamaMalformedResponse) as captured:
        parse_llama_response(raw, sources=SOURCES)
    assert captured.value.raw_response == raw


def test_length_limited_response_is_rejected_even_if_its_json_is_usable():
    with pytest.raises(LlamaTruncatedResponse, match="generation or context limit"):
        parse_llama_response(envelope(reason="length"), sources=SOURCES)


def test_transport_config_is_bounded_and_has_no_tool_or_host_authority(monkeypatch):
    mocked = Mock(return_value=subprocess.CompletedProcess([], 0, b"200\n" + envelope().encode()))
    monkeypatch.setattr("self_healing_ci.llama_model.subprocess.run", mocked)
    backend = LlamaCppBackend(port=8080, max_tokens=256, timeout_seconds=42, temperature=0.0)
    result = backend.repair(EVIDENCE, SOURCES, feedback="Previous attempt had a failing assertion.")

    worker = json.loads(mocked.call_args.kwargs["input"])
    request = json.loads(worker["body"])
    assert worker["port"] == 8080
    assert worker["limit"] == MAX_RESPONSE_BYTES
    assert request["max_tokens"] == 256
    assert request["cache_prompt"] is False
    assert request["reasoning_format"] == "deepseek"
    assert request["stream"] is False
    assert "chat_template_kwargs" not in request
    assert "tools" not in request
    schema = request["response_format"]["json_schema"]["schema"]
    assert "confidence" not in schema["properties"]
    assert json.loads(request["messages"][1]["content"])["previous_validation_feedback"]
    assert mocked.call_args.kwargs["timeout"] == 42
    assert mocked.call_args.kwargs["env"] == {}
    assert "'127.0.0.1'" in mocked.call_args.args[0][-1]
    assert "'/v1/chat/completions'" in mocked.call_args.args[0][-1]
    assert worker["body"] == result.request_json


@pytest.mark.parametrize("effort", ["low", "medium", "high"])
def test_k2_backend_sets_effort_and_preserves_long_reasoning_as_evidence(monkeypatch, effort):
    raw = envelope(model=K2_MODEL, reasoning_content="x" * (MAX_RESPONSE_BYTES + 1))
    mocked = Mock(return_value=subprocess.CompletedProcess([], 0, b"200\n" + raw.encode()))
    monkeypatch.setattr("self_healing_ci.llama_model.subprocess.run", mocked)
    backend = LlamaCppBackend(
        port=8080, max_tokens=32_768, timeout_seconds=42, model=K2_MODEL,
        reasoning_effort=effort,
    )
    result = backend.repair(EVIDENCE, SOURCES)

    worker = json.loads(mocked.call_args.kwargs["input"])
    request = json.loads(worker["body"])
    assert request["model"] == result.metadata["model"] == K2_MODEL
    assert request["chat_template_kwargs"] == {"reasoning_effort": effort}
    assert request["max_tokens"] == 32_768
    assert "tools" not in request
    assert worker["limit"] == 1_048_576
    assert result.raw_response == raw
    assert result.diagnosis.producer == K2_MODEL
    assert result.candidate is not None
    assert result.candidate.producer == K2_MODEL


def test_k2_rejects_unexpected_model_and_oversized_response():
    with pytest.raises(LlamaMalformedResponse, match="unexpected model"):
        parse_llama_response(envelope(), sources=SOURCES, model=K2_MODEL)
    raw = envelope(model=K2_MODEL, reasoning_content="x" * 1_048_576)
    with pytest.raises(LlamaTruncatedResponse, match="byte limit") as captured:
        parse_llama_response(raw, sources=SOURCES, model=K2_MODEL)
    assert len(captured.value.raw_response.encode()) == 1_048_576


def test_session_key_stays_outside_model_prompt_and_evidence(monkeypatch):
    mocked = Mock(return_value=subprocess.CompletedProcess([], 0, b"200\n" + envelope().encode()))
    monkeypatch.setattr("self_healing_ci.llama_model.subprocess.run", mocked)
    key = "temporary_test_key_" * 3
    backend = LlamaCppBackend(port=8080, max_tokens=256, timeout_seconds=5, api_key=key)
    result = backend.repair(EVIDENCE, SOURCES, remaining_seconds=2)
    worker = json.loads(mocked.call_args.kwargs["input"])
    assert worker["api_key"] == key
    assert key not in result.request_json
    assert mocked.call_args.kwargs["timeout"] == 2
    assert key not in repr(mocked.call_args.args)


def test_coordinated_source_replacements_require_explicit_body_mode(monkeypatch):
    sources = {**SOURCES, "src/fees.py": "def fee():\n    return 8\n"}
    final = {**FINAL, "edits": [
        {"path": "src/fees.py", "expected": "8", "replacement": "7"},
        *FINAL["edits"],
    ]}
    raw = envelope(content=json.dumps(final))
    with pytest.raises(LlamaMalformedResponse, match="exactly one edit"):
        parse_llama_response(raw, sources=sources)

    mocked = Mock(return_value=subprocess.CompletedProcess([], 0, b"200\n" + raw.encode()))
    monkeypatch.setattr("self_healing_ci.llama_model.subprocess.run", mocked)
    backend = LlamaCppBackend(port=8080, max_tokens=256, timeout_seconds=1, body_edits=True)
    result = backend.repair(EVIDENCE, sources)
    assert result.candidate is not None
    assert result.candidate.changed_paths == ("src/app.py", "src/fees.py")
    assert result.candidate.patch.count("\n+++ b/") == 2
    request = json.loads(result.request_json)
    assert "only the body of an existing top-level function" in request["messages"][0]["content"]
    schema = request["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["edits"]["maxItems"] == 3


def test_body_mode_rejects_multiple_edits_to_the_same_file():
    final = {**FINAL, "edits": FINAL["edits"] * 2}
    with pytest.raises(LlamaMalformedResponse, match="each file only once"):
        parse_llama_response(envelope(content=json.dumps(final)), sources=SOURCES, body_edits=True)


@pytest.mark.parametrize(("stdout", "returncode", "expected"), [
    (b"503\n{}", 0, LlamaInfrastructureError),
    (b"", 1, LlamaInfrastructureError),
    (b"200", 0, LlamaInfrastructureError),
    (b"200\n\xff", 0, LlamaMalformedResponse),
    (b"200\n" + b"a" * (MAX_RESPONSE_BYTES + 1), 0, LlamaTruncatedResponse),
])
def test_failed_transport_does_not_reach_candidate_parser(
    monkeypatch, stdout, returncode, expected
):
    mocked = Mock(return_value=subprocess.CompletedProcess([], returncode, stdout))
    monkeypatch.setattr("self_healing_ci.llama_model.subprocess.run", mocked)
    backend = LlamaCppBackend(port=8080, max_tokens=256, timeout_seconds=0.2)
    with pytest.raises(expected):
        backend.repair(EVIDENCE, SOURCES)
    mocked.assert_called_once()


def test_timeout_becomes_infrastructure_error_without_retry(monkeypatch):
    mocked = Mock(side_effect=subprocess.TimeoutExpired("worker", 5))
    monkeypatch.setattr("self_healing_ci.llama_model.subprocess.run", mocked)
    backend = LlamaCppBackend(port=8080, max_tokens=256, timeout_seconds=5)
    with pytest.raises(LlamaInfrastructureError, match="deadline exceeded"):
        backend.repair(EVIDENCE, SOURCES)
    mocked.assert_called_once()


def test_context_size_is_checked_before_transport(monkeypatch):
    mocked = Mock()
    monkeypatch.setattr("self_healing_ci.llama_model.subprocess.run", mocked)
    backend = LlamaCppBackend(port=8080, max_tokens=256, timeout_seconds=1, context_bytes=300)
    with pytest.raises(ModelError, match="context exceeds byte limit"):
        backend.repair(EVIDENCE, SOURCES, feedback="é" * 151)
    mocked.assert_not_called()


@pytest.mark.parametrize("changes", [
    {"port": True},
    {"port": 65_536},
    {"max_tokens": -1},
    {"timeout_seconds": float("inf")},
    {"timeout_seconds": float("nan")},
    {"context_bytes": 1_000_000},
    {"body_edits": 1},
    {"api_key": "x" * 32 + "\r\nUnauthorized: value"},
    {"model": "unapproved-model"},
    {"model": K2_MODEL, "reasoning_effort": "unbounded"},
    {"reasoning_effort": "high"},
])
def test_invalid_budget_never_builds_a_backend(changes):
    settings = {"port": 8080, "max_tokens": 256, "timeout_seconds": 5, **changes}
    with pytest.raises(ValueError):
        LlamaCppBackend(**settings)
