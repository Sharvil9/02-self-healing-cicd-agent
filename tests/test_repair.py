"""Controller simulations only; genuine inference acceptance lives in evidence/."""

from dataclasses import replace
from difflib import unified_diff
from pathlib import Path

import pytest

from self_healing_ci.contracts import Diagnosis, PatchCandidate
from self_healing_ci.isolation import ValidationResult
from self_healing_ci.model import ModelError, ModelResponse
from self_healing_ci.repair import repair_repository
from self_healing_ci.state import RepairBudget
from self_healing_ci.workspace import hashes, read_snapshot


@pytest.fixture
def repo(tmp_path):
    source = tmp_path / "src"
    source.mkdir()
    (source / "app.py").write_text("def value():\n    return 1\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_app.py").write_text("# protected original\n")
    return tmp_path


class SimulatedModel:
    model = "explicit-test-double"

    def __init__(self, refusal=None, error=None):
        self.feedback = []
        self.refusal = refusal
        self.error = error

    def repair(self, evidence, sources, feedback=""):
        self.feedback.append(feedback)
        if self.error:
            raise self.error
        candidate = None
        if not self.refusal:
            candidate = PatchCandidate(
                "".join(
                    unified_diff(
                        sources["src/app.py"].splitlines(True),
                        ["def value():\n", "    return 2\n"],
                        fromfile="a/src/app.py",
                        tofile="b/src/app.py",
                    )
                ),
                ("src/app.py",),
                "test double replacement",
                self.model,
            )
        return ModelResponse(
            Diagnosis("simulated", (), (), 0.5, self.model),
            candidate,
            self.refusal,
            "MOCKED",
            "MOCKED",
            0,
            {"mocked": True},
        )


class CorrectingModel:
    model = "explicit-correction-test-double"

    def __init__(self):
        self.feedback = []

    def repair(self, evidence, sources, feedback=""):
        self.feedback.append(feedback)
        old = sources["src/app.py"]
        if len(self.feedback) == 1:
            patch = "".join(
                unified_diff(
                    old.splitlines(True),
                    ["import os\n", "def value():\n", "    return 2\n"],
                    fromfile="a/src/app.py",
                    tofile="b/src/app.py",
                )
            )
        else:
            patch = "".join(
                unified_diff(
                    old.splitlines(True),
                    ["def value():\n", "    return 2\n"],
                    fromfile="a/src/app.py",
                    tofile="b/src/app.py",
                )
            )
        candidate = PatchCandidate(patch, ("src/app.py",), "test double correction", self.model)
        return ModelResponse(
            Diagnosis("simulated", (), (), 0.5, self.model),
            candidate,
            None,
            "MOCKED",
            "MOCKED",
            0,
            {"mocked": True},
        )


FAILURE = ValidationResult(False, 1, "actual simulated assertion output", "", 0)
PASS = ValidationResult(True, 0, "passed", "", 0)


def validator_sequence(results):
    sequence = iter(results)

    class SimulatedValidator:
        def __init__(self, snapshot, image):
            assert isinstance(snapshot, Path)

        def validate(self, request):
            return next(sequence)

    return SimulatedValidator


def test_remaining_error_reaches_next_call_and_attempt_limit_stops(repo):
    model = SimulatedModel()
    original = hashes(read_snapshot(repo))
    report = repair_repository(
        repo,
        model,
        budget=RepairBudget(2, 2, 8),
        validator_factory=validator_sequence([FAILURE, FAILURE, FAILURE]),
    )
    assert report["outcome"] == "exhausted"
    assert report["counters"] == {"attempts": 2, "model_calls": 2, "tool_calls": 6}
    assert "actual simulated assertion output" in model.feedback[1]
    assert hashes(read_snapshot(repo)) == original


@pytest.mark.parametrize(
    ("budget", "expected"),
    [
        (RepairBudget(2, 1, 8), {"attempts": 1, "model_calls": 1, "tool_calls": 4}),
        (RepairBudget(2, 2, 2), {"attempts": 0, "model_calls": 1, "tool_calls": 2}),
    ],
)
def test_independent_caps_stop_entire_path(repo, budget, expected):
    report = repair_repository(
        repo,
        SimulatedModel(),
        budget=budget,
        validator_factory=validator_sequence([FAILURE, FAILURE]),
    )
    assert report["outcome"] == "exhausted"
    assert report["counters"] == expected


def test_oracle_failure_is_terminal_and_never_fed_back(repo):
    model = SimulatedModel()
    report = repair_repository(
        repo,
        model,
        oracle="withheld",
        validator_factory=validator_sequence([FAILURE, PASS, FAILURE]),
    )
    assert report["outcome"] == "rejected"
    assert len(model.feedback) == 1
    assert report["attempts"][0]["oracle"]["passed"] is False


def test_nonfailure_baseline_does_not_call_model(repo):
    model = SimulatedModel()
    report = repair_repository(repo, model, validator_factory=validator_sequence([PASS]))
    assert report["outcome"] == "blocked"
    assert report["counters"]["model_calls"] == 0
    assert not model.feedback


def test_malformed_model_response_retained_without_retry(repo):
    model = SimulatedModel(error=ModelError("malformed", raw_response="{", request_json="{}"))
    report = repair_repository(repo, model, validator_factory=validator_sequence([FAILURE]))
    assert report["outcome"] == "blocked"
    assert report["counters"]["model_calls"] == 1
    assert report["malformed_model_response"] == "{"


def test_timeout_is_terminal(repo):
    report = repair_repository(
        repo,
        SimulatedModel(),
        validator_factory=validator_sequence([FAILURE, replace(FAILURE, timed_out=True)]),
    )
    assert report["outcome"] == "blocked"
    assert report["counters"]["attempts"] == 1


def test_refusal_is_terminal_without_patch_or_validation(repo):
    report = repair_repository(
        repo,
        SimulatedModel(refusal="cannot repair within policy"),
        validator_factory=validator_sequence([FAILURE]),
    )
    assert report["outcome"] == "rejected"
    assert report["counters"]["attempts"] == 0
    assert report["attempts"] == []


def test_patch_rejection_becomes_bounded_model_correction_feedback(repo):
    model = CorrectingModel()
    report = repair_repository(
        repo,
        model,
        budget=RepairBudget(2, 2, 8),
        validator_factory=validator_sequence([FAILURE, PASS]),
    )

    assert report["outcome"] == "verified"
    assert report["counters"] == {"attempts": 1, "model_calls": 2, "tool_calls": 5}
    assert len(report["rejected_proposals"]) == 1
    assert "return-expression" in model.feedback[1]
    assert "edits=[] and a nonempty refusal" in model.feedback[1]
    assert len(report["attempts"]) == 1
