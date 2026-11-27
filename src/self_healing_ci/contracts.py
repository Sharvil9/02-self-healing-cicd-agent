"""Typed, provenance-aware inputs and outputs for a future repair loop."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ContentTrust(StrEnum):
    """Provenance label; untrusted content must never become controller authority."""

    UNTRUSTED = "untrusted"
    CONTROLLER_GENERATED = "controller_generated"


@dataclass(frozen=True, slots=True)
class FailureEvidence:
    """Bounded failure information retrieved from an external CI system."""

    delivery_id: str
    repository: str
    commit_sha: str
    workflow_run_id: int | None
    failed_command: str
    log_excerpt: str
    trust: ContentTrust = ContentTrust.UNTRUSTED

    def __post_init__(self) -> None:
        _require_nonblank("delivery_id", self.delivery_id)
        _require_nonblank("repository", self.repository)
        _require_nonblank("commit_sha", self.commit_sha)
        _require_nonblank("failed_command", self.failed_command)
        _require_nonblank("log_excerpt", self.log_excerpt)
        if self.workflow_run_id is not None and self.workflow_run_id <= 0:
            raise ValueError("workflow_run_id must be positive")


@dataclass(frozen=True, slots=True)
class Diagnosis:
    """A model or deterministic diagnosis that remains untrusted until corroborated."""

    summary: str
    suspected_paths: tuple[str, ...]
    evidence_references: tuple[str, ...]
    confidence: float
    producer: str

    def __post_init__(self) -> None:
        _require_nonblank("summary", self.summary)
        _require_nonblank("producer", self.producer)
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be between 0.0 and 1.0")


@dataclass(frozen=True, slots=True)
class PatchCandidate:
    """An untrusted patch proposal with a separately declared changed-file list."""

    patch: str
    changed_paths: tuple[str, ...]
    rationale: str
    producer: str

    def __post_init__(self) -> None:
        _require_nonblank("patch", self.patch)
        _require_nonblank("rationale", self.rationale)
        _require_nonblank("producer", self.producer)


def _require_nonblank(field_name: str, value: str) -> None:
    if not value.strip():
        raise ValueError(f"{field_name} must not be blank")
