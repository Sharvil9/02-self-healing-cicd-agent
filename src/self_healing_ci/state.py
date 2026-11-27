"""Explicit repair-run states and non-bypassable local budgets."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final


class RepairState(StrEnum):
    RECEIVED = "received"
    TRIAGED = "triaged"
    CANDIDATE_READY = "candidate_ready"
    VALIDATING = "validating"
    VERIFIED = "verified"
    REJECTED = "rejected"
    BLOCKED = "blocked"
    EXHAUSTED = "exhausted"


TERMINAL_STATES: Final = frozenset(
    {
        RepairState.VERIFIED,
        RepairState.REJECTED,
        RepairState.BLOCKED,
        RepairState.EXHAUSTED,
    }
)

LEGAL_TRANSITIONS: Final = {
    RepairState.RECEIVED: frozenset(
        {RepairState.TRIAGED, RepairState.REJECTED, RepairState.BLOCKED, RepairState.EXHAUSTED}
    ),
    RepairState.TRIAGED: frozenset(
        {
            RepairState.CANDIDATE_READY,
            RepairState.REJECTED,
            RepairState.BLOCKED,
            RepairState.EXHAUSTED,
        }
    ),
    RepairState.CANDIDATE_READY: frozenset(
        {
            RepairState.VALIDATING,
            RepairState.REJECTED,
            RepairState.BLOCKED,
            RepairState.EXHAUSTED,
        }
    ),
    RepairState.VALIDATING: frozenset(
        {
            RepairState.TRIAGED,
            RepairState.VERIFIED,
            RepairState.REJECTED,
            RepairState.BLOCKED,
            RepairState.EXHAUSTED,
        }
    ),
    RepairState.VERIFIED: frozenset(),
    RepairState.REJECTED: frozenset(),
    RepairState.BLOCKED: frozenset(),
    RepairState.EXHAUSTED: frozenset(),
}


class StateTransitionError(RuntimeError):
    """A repair run tried to take an illegal or terminal-state transition."""


class RepairBudgetExceeded(RuntimeError):
    """A resource cap was hit and the run was placed in its terminal state."""


@dataclass(frozen=True, slots=True)
class RepairBudget:
    """Independent hard caps for attempts, model calls, and tool calls."""

    max_attempts: int = 2
    max_model_calls: int = 4
    max_tool_calls: int = 12

    def __post_init__(self) -> None:
        if min(self.max_attempts, self.max_model_calls, self.max_tool_calls) <= 0:
            raise ValueError("all repair budget limits must be positive")


@dataclass(frozen=True, slots=True)
class StateTransition:
    sequence: int
    from_state: RepairState
    to_state: RepairState
    reason: str


@dataclass(slots=True)
class RepairRun:
    """Deterministic state and resource ledger for one repair delivery."""

    run_id: str
    budget: RepairBudget = field(default_factory=RepairBudget)
    state: RepairState = RepairState.RECEIVED
    attempts_used: int = 0
    model_calls_used: int = 0
    tool_calls_used: int = 0
    history: list[StateTransition] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.run_id.strip():
            raise ValueError("run_id must not be blank")
        if self.state is not RepairState.RECEIVED:
            raise ValueError("a RepairRun must begin in received state")

    @property
    def is_terminal(self) -> bool:
        return self.state in TERMINAL_STATES

    def transition(self, target: RepairState, reason: str) -> StateTransition:
        """Move only along the finite state graph and preserve an audit record."""

        if self.state is RepairState.CANDIDATE_READY and target is RepairState.VALIDATING:
            raise StateTransitionError("enter validating only through start_attempt")
        return self._transition(target, reason)

    def _transition(self, target: RepairState, reason: str) -> StateTransition:
        if not reason.strip():
            raise StateTransitionError("transition reason must not be blank")
        if target not in LEGAL_TRANSITIONS[self.state]:
            raise StateTransitionError(f"illegal transition: {self.state} -> {target}")
        transition = StateTransition(
            sequence=len(self.history) + 1,
            from_state=self.state,
            to_state=target,
            reason=reason,
        )
        self.state = target
        self.history.append(transition)
        return transition

    def start_attempt(self, reason: str = "repair attempt started") -> StateTransition:
        """Atomically consume an attempt and enter validation."""

        if self.state is not RepairState.CANDIDATE_READY:
            raise StateTransitionError("attempts can start only from candidate_ready")
        if not reason.strip():
            raise StateTransitionError("transition reason must not be blank")
        self._consume("attempts_used", self.budget.max_attempts, "repair attempt")
        return self._transition(RepairState.VALIDATING, reason)

    def consume_model_call(self) -> None:
        self._consume("model_calls_used", self.budget.max_model_calls, "model call")

    def consume_tool_call(self) -> None:
        self._consume("tool_calls_used", self.budget.max_tool_calls, "tool call")

    def _consume(self, attribute: str, maximum: int, label: str) -> None:
        if self.is_terminal:
            raise RepairBudgetExceeded(f"cannot consume {label} in terminal state")
        used = getattr(self, attribute)
        if used >= maximum:
            self.transition(RepairState.EXHAUSTED, f"{label} budget exhausted")
            raise RepairBudgetExceeded(f"{label} budget exhausted")
        setattr(self, attribute, used + 1)
