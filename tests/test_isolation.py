from __future__ import annotations

import pytest

from self_healing_ci.contracts import PatchCandidate
from self_healing_ci.isolation import NetworkMode, SandboxSpec, ValidationRequest


def _candidate() -> PatchCandidate:
    return PatchCandidate(
        patch="diff --git a/src/example.py b/src/example.py",
        changed_paths=("src/example.py",),
        rationale="Fix controlled error.",
        producer="test-model",
    )


def test_default_sandbox_contract_denies_network_and_credentials() -> None:
    spec = SandboxSpec()

    assert spec.network_mode is NetworkMode.DENY
    assert spec.allowed_network_hosts == ()
    assert spec.source_read_only is True
    assert spec.host_workspace_access is False


def test_allowlist_mode_requires_explicit_hosts() -> None:
    with pytest.raises(ValueError, match="allowlist"):
        SandboxSpec(network_mode=NetworkMode.ALLOWLIST)


def test_validation_commands_are_nonempty_controller_owned_argvs() -> None:
    with pytest.raises(ValueError, match="nonblank tokens"):
        ValidationRequest(
            repository_revision="abc123",
            candidate=_candidate(),
            commands=(("pytest", " "),),
        )
