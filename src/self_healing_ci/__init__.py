"""Contracts and safety controls for the self-healing CI/CD agent."""

from .contracts import ContentTrust, Diagnosis, FailureEvidence, PatchCandidate
from .isolation import CredentialMode, NetworkMode, SandboxSpec, ValidationRequest, ValidationResult
from .policy import PatchSafetyDecision, PatchSafetyPolicy
from .state import RepairBudget, RepairRun, RepairState

__all__ = [
    "ContentTrust",
    "CredentialMode",
    "Diagnosis",
    "FailureEvidence",
    "NetworkMode",
    "PatchCandidate",
    "PatchSafetyDecision",
    "PatchSafetyPolicy",
    "RepairBudget",
    "RepairRun",
    "RepairState",
    "SandboxSpec",
    "ValidationRequest",
    "ValidationResult",
]

__version__ = "0.1.0"
