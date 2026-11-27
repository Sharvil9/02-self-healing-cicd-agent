"""Interfaces at the model, validator and GitHub boundaries."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from .contracts import Diagnosis, FailureEvidence, PatchCandidate
from .isolation import ValidationRequest, ValidationResult

if TYPE_CHECKING:
    from .github_gateway import GitHubFailure


class ModelBackend(Protocol):
    """Produce untrusted structured reasoning and a candidate patch."""

    def diagnose(self, evidence: FailureEvidence) -> Diagnosis: ...

    def propose_patch(self, evidence: FailureEvidence, diagnosis: Diagnosis) -> PatchCandidate: ...


class IsolatedValidator(Protocol):
    """Validate an approved candidate without exposing controller authority."""

    def validate(self, request: ValidationRequest) -> ValidationResult: ...


class GitHubGateway(Protocol):
    """Read an authorized, immutable GitHub Actions failure snapshot."""

    def retrieve_workflow_failure(self, repository: str, run_id: int) -> GitHubFailure: ...
