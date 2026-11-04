from __future__ import annotations

from self_healing_ci.contracts import PatchCandidate
from self_healing_ci.policy import PatchSafetyPolicy


def _candidate(*paths: str, patch: str = "diff --git a/src/app.py b/src/app.py") -> PatchCandidate:
    return PatchCandidate(
        patch=patch,
        changed_paths=paths,
        rationale="Correct a source defect.",
        producer="test-model",
    )


def test_default_policy_allows_small_source_only_patch() -> None:
    decision = PatchSafetyPolicy().evaluate(_candidate("src/package/module.py"))

    assert decision.approved
    assert decision.reasons == ()


def test_default_policy_rejects_tests_and_workflows() -> None:
    decision = PatchSafetyPolicy().evaluate(
        _candidate("src/package/module.py", "tests/test_module.py", ".github/workflows/ci.yml")
    )

    assert not decision.approved
    assert "protected path: tests/test_module.py" in decision.reasons
    assert "protected path: .github/workflows/ci.yml" in decision.reasons


def test_default_policy_rejects_traversal_and_outside_paths() -> None:
    decision = PatchSafetyPolicy().evaluate(_candidate("../secrets.txt", "package/module.py"))

    assert not decision.approved
    assert "invalid changed path: '../secrets.txt'" in decision.reasons
    assert "path is outside allowed prefixes: package/module.py" in decision.reasons


def test_default_policy_rejects_oversized_patch() -> None:
    oversized_patch = "x" * (PatchSafetyPolicy().max_patch_bytes + 1)
    decision = PatchSafetyPolicy().evaluate(
        _candidate("src/package/module.py", patch=oversized_patch)
    )

    assert not decision.approved
    assert "patch exceeds maximum byte size" in decision.reasons
