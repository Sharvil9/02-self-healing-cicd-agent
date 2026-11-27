"""Parser and mocked-transport checks; these do not demonstrate model inference."""

from __future__ import annotations

import json
import subprocess
from unittest.mock import Mock

import pytest

from self_healing_ci.contracts import FailureEvidence
from self_healing_ci.model import (
    MAX_CONTEXT_BYTES,
    MAX_RESPONSE_BYTES,
    PRIMARY_MODEL,
    ModelError,
    OllamaBackend,
    parse_response,
)

MODEL = "gemma4:12b"
SOURCES = {"src/app.py": "return 2\n"}


def output(**changes):
    value = {
        "diagnosis": "The failure log shows an extra increment.",
        "confidence": 0.8,
        "edits": [
            {
                "path": "src/app.py",
                "expected": "return 2\n",
                "replacement": "return 1\n",
            }
        ],
        "rationale": "Remove the extra increment without changing the tests.",
        "refusal": None,
    }
    value.update(changes)
    return value


def envelope(content=None, **changes):
    value = {
        "model": MODEL,
        "done": True,
        "done_reason": "stop",
        "message": {"role": "assistant", "content": json.dumps(content or output())},
        "eval_count": 80,
    }
    value.update(changes)
    return json.dumps(value)


def evidence():
    return FailureEvidence(
        "delivery",
        "controlled-fixture",
        "a" * 40,
        None,
        "pytest -q",
        "assert 2 == 1",
    )


def test_parser_preserves_raw_output_and_untrusted_diagnosis():
    raw = envelope()
    parsed = parse_response(
        raw, model=MODEL, sources=SOURCES, request_json="request", duration_seconds=0.2
    )
    assert parsed.raw_response == raw
    assert parsed.request_json == "request"
    assert parsed.diagnosis.producer == MODEL
    assert parsed.candidate.changed_paths == ("src/app.py",)
    assert parsed.metadata["eval_count"] == 80
    assert parsed.metadata["proposal_format"] == "exact_replacement_v1"
    assert parsed.metadata["canonical_diff_generated"] is True
    assert parsed.duration_seconds == 0.2


def test_model_can_explicitly_refuse_without_proposing_edits():
    parsed = parse_response(
        envelope(
            output(
                refusal="Contradictory tests require unauthorized changes.",
                edits=[],
            )
        ),
        model=MODEL,
    )
    assert parsed.candidate is None
    assert parsed.refusal == "Contradictory tests require unauthorized changes."


def test_exact_replacement_becomes_a_canonical_unified_diff():
    parsed = parse_response(envelope(), model=MODEL, sources=SOURCES)

    assert parsed.candidate is not None
    assert parsed.candidate.patch == (
        "--- a/src/app.py\n"
        "+++ b/src/app.py\n"
        "@@ -1 +1 @@\n"
        "-return 2\n"
        "+return 1\n"
    )


def test_deepseek_thinking_cannot_supply_a_patch(monkeypatch):
    # The actual DeepSeek tag emits thinking separately. Even valid patch JSON
    # in that channel cannot override a refusal in the final response.
    reasoning = json.dumps(output())
    refusal = output(edits=[], refusal="Required test changes are outside policy.")
    raw = envelope(
        model=PRIMARY_MODEL,
        message={"role": "assistant", "thinking": reasoning, "content": json.dumps(refusal)},
    )
    transport = Mock(return_value=subprocess.CompletedProcess([], 0, raw.encode(), b""))
    monkeypatch.setattr("self_healing_ci.model.subprocess.run", transport)

    result = OllamaBackend().repair(evidence(), SOURCES)
    assert result.candidate is None
    assert result.refusal == refusal["refusal"]
    request = json.loads(result.request_json)
    assert "think" not in request
    assert request["model"] == PRIMARY_MODEL
    assert request["options"]["num_ctx"] == 4096
    assert request["options"]["num_predict"] == 1024
    assert transport.call_args.kwargs["timeout"] == 270

    thinking_only = envelope(
        model=PRIMARY_MODEL,
        message={"role": "assistant", "thinking": reasoning, "content": ""},
    )
    with pytest.raises(ModelError, match="invalid model response"):
        parse_response(thinking_only, model=PRIMARY_MODEL, sources=SOURCES)


def test_expression_only_replacement_is_admitted_when_result_keeps_final_lf():
    sources = {"src/app.py": "def value():\n    return 2\n"}
    parsed = parse_response(
        envelope(
            output(
                edits=[
                    {
                        "path": "src/app.py",
                        "expected": "2",
                        "replacement": "1",
                    }
                ]
            )
        ),
        model=MODEL,
        sources=sources,
    )

    assert parsed.candidate is not None
    assert "+    return 1\n" in parsed.candidate.patch


@pytest.mark.parametrize(
    "changes",
    [
        {"done": False},
        {"done_reason": "length"},
        {"model": "unexpected-model"},
        {"message": {"role": "user", "content": "{}"}},
        {"message": {"role": "assistant", "content": "{}", "tool_calls": [{"name": "shell"}]}},
        {"message": {"role": "assistant", "content": "not json"}},
    ],
)
def test_invalid_or_truncated_envelopes_are_rejected(changes):
    raw = envelope(**changes)
    with pytest.raises(ModelError) as captured:
        parse_response(raw, model=MODEL)
    assert captured.value.raw_response == raw


@pytest.mark.parametrize(
    "changes",
    [
        {"confidence": float("nan")},
        {"confidence": True},
        {"confidence": 1.2},
        {"confidence": 100},
        {"edits": []},
        {"edits": "src/app.py"},
        {"edits": [None]},
        {"edits": [{"path": "src/app.py"}]},
        {
            "edits": [
                {"path": "src/missing.py", "expected": "return 2\n", "replacement": "return 1\n"}
            ]
        },
        {
            "edits": [
                {"path": "src/app.py", "expected": "not present\n", "replacement": "return 1\n"}
            ]
        },
        {"edits": output()["edits"] * 2},
        {"refusal": "Cannot repair"},
        {"refusal": False},
        {"diagnosis": " "},
        {"rationale": 7},
        {"command": "rm -rf /"},
    ],
)
def test_exact_schema_rejects_malformed_model_output(changes):
    with pytest.raises(ModelError):
        parse_response(envelope(output(**changes)), model=MODEL, sources=SOURCES)


def test_duplicate_keys_and_markdown_fences_are_rejected():
    fenced = chr(96) * 3 + "json\n{}\n" + chr(96) * 3
    for content in ['{"diagnosis":"first","diagnosis":"second"}', fenced]:
        with pytest.raises(ModelError):
            parse_response(
                envelope(message={"role": "assistant", "content": content}),
                model=MODEL,
            )


def test_error_evidence_is_bounded_in_bytes_even_with_multibyte_text():
    with pytest.raises(ModelError) as captured:
        parse_response("é" * MAX_RESPONSE_BYTES, model=MODEL)
    assert len(captured.value.raw_response.encode()) <= MAX_RESPONSE_BYTES


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1:11434",
        "http://example.com",
        "http://localhost",
        "http://user:password@127.0.0.1",
        "http://127.0.0.1/path",
        "http://127.0.0.1?proxy=yes",
        "http://127.0.0.1#fragment",
    ],
)
def test_transport_rejects_nonliteral_or_credentialed_origins(url):
    with pytest.raises(ValueError):
        OllamaBackend(base_url=url)


@pytest.mark.parametrize("model", ["qwen:4b", "namespace/QWEN-custom", "gemma4:cloud"])
def test_disallowed_models_are_rejected(model):
    with pytest.raises(ValueError):
        OllamaBackend(model=model)


def test_inference_request_uses_bounded_json_protocol_and_clean_worker_environment(monkeypatch):
    transport = Mock(
        return_value=subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=envelope().encode(),
            stderr=b"",
        )
    )
    monkeypatch.setattr("self_healing_ci.model.subprocess.run", transport)
    result = OllamaBackend(model=MODEL, base_url="http://127.0.0.1:11435", think=False).repair(
        evidence(),
        SOURCES,
        feedback="previous attempt failed",
    )
    transport.assert_called_once()
    kwargs = transport.call_args.kwargs
    assert kwargs["env"] == {}
    assert kwargs["timeout"] == 120
    request = json.loads(result.request_json)
    assert request["model"] == MODEL
    assert request["stream"] is False
    assert request["think"] is False
    assert request["keep_alive"] == 0
    assert request["options"]["num_predict"] == 384
    assert "tools" not in request
    context = json.loads(request["messages"][1]["content"])
    assert context["previous_validation_feedback"] == "previous attempt failed"
    assert json.loads(kwargs["input"])["port"] == 11435


@pytest.mark.parametrize(
    ("edits", "sources"),
    [
        (
            [{"path": "src/app.py", "expected": "return 2\n", "replacement": "return 1"}],
            SOURCES,
        ),
        (
            [{"path": "src/app.py", "expected": "return 2\n", "replacement": "return 1\n"}],
            {"src/app.py": "return 2\nreturn 2\n"},
        ),
    ],
)
def test_exact_replacement_must_preserve_a_unique_lf_terminated_source(edits, sources):
    with pytest.raises(ModelError):
        parse_response(envelope(output(edits=edits)), model=MODEL, sources=sources)


def test_model_without_thinking_capability_omits_optional_field(monkeypatch):
    raw = json.loads(envelope())
    raw["model"] = "codellama-7b:latest"
    transport = Mock(
        return_value=subprocess.CompletedProcess(
            args=[], returncode=0, stdout=json.dumps(raw).encode(), stderr=b""
        )
    )
    monkeypatch.setattr("self_healing_ci.model.subprocess.run", transport)

    OllamaBackend(model="codellama-7b:latest", think=None).repair(
        evidence(), SOURCES
    )

    request = json.loads(transport.call_args.kwargs["input"])["body"]
    assert "think" not in json.loads(request)


def test_context_limit_prevents_transport_invocation(monkeypatch):
    transport = Mock()
    monkeypatch.setattr("self_healing_ci.model.subprocess.run", transport)
    with pytest.raises(ModelError, match="context exceeds"):
        OllamaBackend().repair(evidence(), {"src/app.py": "é" * MAX_CONTEXT_BYTES})
    transport.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        subprocess.TimeoutExpired(cmd="worker", timeout=0.1, output=b"partial response"),
        OSError("worker unavailable"),
    ],
)
def test_transport_failures_are_reported_without_hidden_retries(monkeypatch, error):
    transport = Mock(side_effect=error)
    monkeypatch.setattr("self_healing_ci.model.subprocess.run", transport)
    with pytest.raises(ModelError) as captured:
        OllamaBackend().repair(evidence(), {"src/app.py": "return 2"})
    transport.assert_called_once()
    assert captured.value.request_json
    if isinstance(error, subprocess.TimeoutExpired):
        assert captured.value.raw_response == "partial response"


@pytest.mark.parametrize(
    "returncode,stdout",
    [
        (3, b'{"error":"unavailable"}'),
        (0, b"x" * (MAX_RESPONSE_BYTES + 1)),
        (0, b"\xff invalid UTF-8"),
    ],
)
def test_failed_oversized_and_non_utf8_transport_responses_fail_closed(
    monkeypatch,
    returncode,
    stdout,
):
    transport = Mock(
        return_value=subprocess.CompletedProcess(
            args=[],
            returncode=returncode,
            stdout=stdout,
            stderr=b"",
        )
    )
    monkeypatch.setattr("self_healing_ci.model.subprocess.run", transport)
    with pytest.raises(ModelError):
        OllamaBackend().repair(evidence(), {"src/app.py": "return 2"})
    transport.assert_called_once()
