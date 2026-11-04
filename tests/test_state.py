from __future__ import annotations

import pytest

from self_healing_ci.state import (
    RepairBudget,
    RepairBudgetExceeded,
    RepairRun,
    RepairState,
    StateTransitionError,
)


def _candidate_ready_run(*, budget: RepairBudget | None = None) -> RepairRun:
    run = RepairRun(run_id="delivery-1", budget=budget or RepairBudget())
    run.transition(RepairState.TRIAGED, "failure evidence parsed")
    run.transition(RepairState.CANDIDATE_READY, "candidate passed patch gate")
    return run


def test_repair_run_records_a_valid_verified_path() -> None:
    run = _candidate_ready_run()

    run.start_attempt()
    run.transition(RepairState.VERIFIED, "fixed command set passed")

    assert run.is_terminal
    assert run.state is RepairState.VERIFIED
    assert run.attempts_used == 1
    assert [transition.sequence for transition in run.history] == [1, 2, 3, 4]


def test_repair_run_rejects_illegal_transition() -> None:
    run = RepairRun(run_id="delivery-2")

    with pytest.raises(StateTransitionError, match="illegal transition"):
        run.transition(RepairState.VERIFIED, "skips validation")


def test_validation_cannot_bypass_attempt_consumption() -> None:
    run = _candidate_ready_run()

    with pytest.raises(StateTransitionError, match="start_attempt"):
        run.transition(RepairState.VALIDATING, "skips attempt accounting")

    assert run.attempts_used == 0
    assert run.state is RepairState.CANDIDATE_READY


def test_attempt_budget_exhausts_the_run_deterministically() -> None:
    budget = RepairBudget(max_attempts=1, max_model_calls=2, max_tool_calls=2)
    run = _candidate_ready_run(budget=budget)
    run.start_attempt()
    run.transition(RepairState.TRIAGED, "validation found a remaining error")
    run.transition(RepairState.CANDIDATE_READY, "corrected candidate passed patch gate")

    with pytest.raises(RepairBudgetExceeded, match="repair attempt budget exhausted"):
        run.start_attempt()

    assert run.state is RepairState.EXHAUSTED
    assert run.is_terminal


def test_terminal_runs_cannot_consume_more_resources() -> None:
    run = _candidate_ready_run()
    run.transition(RepairState.REJECTED, "unsafe path requested")

    with pytest.raises(RepairBudgetExceeded, match="terminal state"):
        run.consume_model_call()
