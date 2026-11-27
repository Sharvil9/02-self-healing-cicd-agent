"""Contracts for a future isolated validator, with secure M01 defaults."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from .contracts import PatchCandidate


class NetworkMode(StrEnum):
    DENY = "deny"
    ALLOWLIST = "allowlist"


class CredentialMode(StrEnum):
    NONE = "none"


@dataclass(frozen=True, slots=True)
class SandboxSpec:
    """Minimum controls an actual validator implementation must honor."""

    wall_timeout_seconds: int = 180
    cpu_timeout_seconds: int = 120
    memory_limit_mb: int = 2048
    max_output_bytes: int = 1_000_000
    source_read_only: bool = True
    candidate_overlay_writable: bool = True
    host_workspace_access: bool = False
    credential_mode: CredentialMode = CredentialMode.NONE
    network_mode: NetworkMode = NetworkMode.DENY
    allowed_network_hosts: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if min(
            self.wall_timeout_seconds,
            self.cpu_timeout_seconds,
            self.memory_limit_mb,
            self.max_output_bytes,
        ) <= 0:
            raise ValueError("sandbox resource limits must be positive")
        if not self.source_read_only:
            raise ValueError("source input must remain read-only")
        if not self.candidate_overlay_writable:
            raise ValueError("candidate changes require a writable overlay")
        if self.host_workspace_access:
            raise ValueError("validator must not access the host workspace")
        if self.credential_mode is not CredentialMode.NONE:
            raise ValueError("M01 validator contracts permit no credentials")
        if self.network_mode is NetworkMode.DENY and self.allowed_network_hosts:
            raise ValueError("deny network mode cannot include allowed hosts")
        if self.network_mode is NetworkMode.ALLOWLIST and not self.allowed_network_hosts:
            raise ValueError("allowlist network mode requires at least one host")


@dataclass(frozen=True, slots=True)
class ValidationRequest:
    """A controller-owned validation plan; commands are not model-selected."""

    repository_revision: str
    candidate: PatchCandidate
    commands: tuple[tuple[str, ...], ...]
    sandbox: SandboxSpec = field(default_factory=SandboxSpec)

    def __post_init__(self) -> None:
        if not self.repository_revision.strip():
            raise ValueError("repository_revision must not be blank")
        if not self.commands:
            raise ValueError("at least one controller-owned command is required")
        has_invalid_command = any(
            not command or any(not token.strip() for token in command) for command in self.commands
        )
        if has_invalid_command:
            raise ValueError("verification commands must contain nonblank tokens")


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """Evidence returned by a future isolated validator."""

    passed: bool
    exit_code: int
    stdout: str
    stderr: str
    duration_seconds: float
    timed_out: bool = False
    output_limited: bool = False
    metadata: dict[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.duration_seconds < 0:
            raise ValueError("duration_seconds must not be negative")
        expected_passed = self.exit_code == 0 and not self.timed_out and not self.output_limited
        if self.passed != expected_passed:
            raise ValueError("passed must match exit code and resource-limit outcome")
