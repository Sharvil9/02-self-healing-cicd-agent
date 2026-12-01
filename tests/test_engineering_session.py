"""Controller regressions for the revisioned workspace and protected gates."""

import json
from unittest.mock import Mock

import pytest

from self_healing_ci.candidate_workspace import WorkspacePolicy
from self_healing_ci.engineering_session import (
    EXECUTION_RESERVE_SECONDS,
    EngineeringLimits,
    parse_batch,
    run_engineering,
)
from self_healing_ci.isolation import ValidationResult
from self_healing_ci.llama_model import K2_MODEL

SRC = "src/convert.py"
TEST = "tests/test_conversion.py"
SOURCES = {SRC: b"def convert(x):\n    return x + 1\n", TEST: b"# protected\n"}
META = {"cleanup_confirmed": True}
RED = ValidationResult(
    False, 1, "FAILED tests/test_conversion.py::test_units\n1 failed in 0.01s", "", 0,
    metadata=META,
)
GREEN = ValidationResult(True, 0, "1 passed in 0.01s", "", 0, metadata=META)


def event(action, **args):
    return {"action": action, "args": args}


def payload(*actions):
    return json.dumps({"model": K2_MODEL, "choices": [{
        "finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps({
            "note": "Check conversion", "actions": actions,
        })},
    }]})


def model(*batches):
    session = Mock(model=K2_MODEL)
    session.investigate.side_effect = [(payload(*batch), 0.1) for batch in batches]
    return session


def change(path, expected, replacement):
    return {"kind": "replace", "path": path, "expected": expected, "replacement": replacement}


def test_live_revision_drives_read_diagnostic_and_final_verification():
    session = model(
        [event("read", path=SRC, start=0, count=40)],
        [event("edit", revision=0, changes=[change(SRC, "x + 1", "x + 2")]),
         event("read", path=SRC, start=1, count=40), event("diagnose", path=TEST)],
        [event("edit", revision=1, changes=[change(SRC, "x + 2", "x")]),
         event("diff", path=SRC), event("verify")],
    )
    observed = []

    def validate(files, path, remaining):
        observed.append((files[SRC], path))
        assert files[TEST] == SOURCES[TEST] and remaining > 0
        return GREEN if b"return x\n" in files[SRC] else RED

    oracle = Mock(return_value=GREEN)
    report, final = run_engineering(
        SOURCES, session, WorkspacePolicy(), validate, verify_independent=oracle,
    )
    assert report["outcome"] == "verified" and report["revision"] == 2
    assert report["validation_revision"] == 2
    assert final[SRC] == b"def convert(x):\n    return x\n"
    assert observed == [
        (SOURCES[SRC], None), (b"def convert(x):\n    return x + 2\n", TEST),
        (final[SRC], None),
    ]
    assert "x + 2" in session.investigate.call_args_list[-1].args[0]["messages"][1]["content"]
    assert oracle.call_args.args[0] == final


def test_stale_and_protected_edits_and_malformed_actions_fail_without_execution():
    session = model(
        [event("edit", revision=1, changes=[change(SRC, "x + 1", "x")]), event("verify")],
        [event("edit", revision=0, changes=[change(TEST, "# protected", "# hidden")])],
        [event("verify", command="pytest")],
    )
    validator = Mock(return_value=RED)
    report, final = run_engineering(SOURCES, session, WorkspacePolicy(), validator)
    assert final is None and report["revision"] == 0 and report["outcome"] == "blocked"
    assert report["changed_paths"] == ()
    validator.assert_called_once()
    assert "non-progress" in report["reason"]


def test_green_pytest_cannot_bypass_independent_check():
    session = model([event("edit", revision=0, changes=[change(SRC, "x + 1", "x")]),
                     event("verify")])
    validator = Mock(side_effect=[RED, GREEN])
    oracle = Mock(return_value=RED)
    report, final = run_engineering(
        SOURCES, session, WorkspacePolicy(), validator, verify_independent=oracle,
    )
    assert report["outcome"] == "independent_check_failed" and final is None
    assert session.investigate.call_count == 1
    assert oracle.call_count == 1


def test_batches_are_validated_before_dispatch_and_charged_to_budget():
    with pytest.raises(ValueError, match="invalid arguments"):
        parse_batch(payload(event("tree"), event("revert", revision=True, target=0)), K2_MODEL, 8)
    malformed = {**change(SRC, "x + 1", "x"), "kind": "exec"}
    with pytest.raises(ValueError, match="malformed edit"):
        parse_batch(payload(event("tree"), event("edit", revision=0, changes=[malformed])),
                    K2_MODEL, 8)
    session = model([event("tree"), event("ci")])
    report, final = run_engineering(
        SOURCES, session, WorkspacePolicy(), Mock(return_value=RED),
        limits=EngineeringLimits(tools=1),
    )
    assert final is None and report["tool_actions"] == 1
    assert "budget exhausted" in report["reason"]


def test_edit_keeps_unrelated_evidence_and_rejects_reapplying_current_bytes():
    other = "src/units.py"
    original = SOURCES | {other: b"import math\nSCALE = 100\n"}
    edit = change(SRC, "x + 1", "(x + 1) * 100")
    session = model(
        [event("read", path=SRC, start=1, count=2), event("read", path=other, start=1, count=2),
         event("imports", path=other), event("search", query="x + 1")],
        [event("edit", revision=0, changes=[edit])],
        [event("edit", revision=1, changes=[edit])],
        [event("read", path=other, start=1, count=10), event("verify")],
    )
    validator = Mock(side_effect=[RED, GREEN])
    report, final = run_engineering(original, session, WorkspacePolicy(), validator)
    assert report["outcome"] == "verified" and report["revision"] == 1
    assert final[SRC] == b"def convert(x):\n    return (x + 1) * 100\n"
    current = json.loads(session.investigate.call_args_list[2].args[0]["messages"][1]["content"])
    assert list(current["known_code"]) == [f"{other}:1"]
    assert [(item["action"], item["revision"]) for item in current["observations"]] == [
        ("imports", 1),
    ]
    assert current["latest_change"]["applied_changes"] == [{"path": SRC, "kind": "modified"}]
    assert "+    return (x + 1) * 100\n" in current["latest_change"]["diff"]
    assert current["latest_change"]["from_revision"] == 0
    assert current["latest_change"]["revision"] == 1
    repeated = report["trace"][2]["events"][0]
    assert "already applied in revision 1" in repeated["error"]
    assert report["action_dispositions"] == {"useful": 6, "redundant": 1, "rejected": 1}


def test_inference_and_diagnostics_leave_time_and_slots_for_both_gates():
    session = model(
        [event("diagnose", path=TEST)],
        [event("edit", revision=0, changes=[change(SRC, "x + 1", "x")]), event("verify")],
    )
    validator = Mock(side_effect=[RED, GREEN])
    oracle = Mock(return_value=GREEN)
    report, final = run_engineering(
        SOURCES, session, WorkspacePolicy(), validator, verify_independent=oracle,
        limits=EngineeringLimits(seconds=450, executions=3),
    )
    assert report["outcome"] == "verified" and final is not None
    assert report["verification_reserve_seconds"] == 2 * EXECUTION_RESERVE_SECONDS
    assert validator.call_count == 2 and oracle.call_count == 1
    assert validator.call_args.args[2] >= EXECUTION_RESERVE_SECONDS
    assert oracle.call_args.args[1] >= EXECUTION_RESERVE_SECONDS
    assert "diagnostic budget reserved" in report["trace"][0]["events"][0]["error"]
    assert session.investigate.call_args.args[1] < 450 - 2 * EXECUTION_RESERVE_SECONDS
