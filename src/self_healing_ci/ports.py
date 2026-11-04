"""Replaceable interfaces; concrete adapters are intentionally absent in M01."""

from __future__ import annotations

from typing import Protocol

from .contracts import Diagnosis, FailureEvidence, PatchCandidate
from .isolation import ValidationRequest, ValidationResult


class ModelBackend(Protocol):
    """Produce untrusted structured reasoning and a candidate patch."""

    def diagnose(self, evidence: FailureEvidence) -> Diagnosis: ...

    def propose_patch(self, evidence: FailureEvidence, diagnosis: Diagnosis) -> PatchCandidate: ...


class IsolatedValidator(Protocol):
    """Validate an approved candidate without exposing controller authority."""

    def validate(self, request: ValidationRequest) -> ValidationResult: ...


class GitHubGateway(Protocol):
    """Future GitHub boundary, intentionally unimplemented in M01."""

    def retrieve_workflow_failure(self, delivery_id: str) -> FailureEvidence: ...

    def create_reviewable_pull_request(
        self,
        candidate: PatchCandidate,
        validation: ValidationResult,
    ) -> str: ...
