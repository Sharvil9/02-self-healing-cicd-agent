from __future__ import annotations

import pytest

from self_healing_ci.contracts import Diagnosis, FailureEvidence, PatchCandidate


def test_failure_evidence_requires_nonblank_untrusted_fields() -> None:
    with pytest.raises(ValueError, match="repository"):
        FailureEvidence(
            delivery_id="delivery-1",
            repository=" ",
            commit_sha="a" * 40,
            workflow_run_id=1,
            failed_command="pytest -q",
            log_excerpt="FAILED tests/test_example.py::test_example",
        )


def test_diagnosis_confidence_is_bounded() -> None:
    with pytest.raises(ValueError, match="confidence"):
        Diagnosis(
            summary="Likely off-by-one error",
            suspected_paths=("src/example.py",),
            evidence_references=("log:1",),
            confidence=1.1,
            producer="test-model",
        )


def test_patch_candidate_requires_a_declared_rationale_and_producer() -> None:
    with pytest.raises(ValueError, match="rationale"):
        PatchCandidate(
            patch="diff --git a/src/example.py b/src/example.py",
            changed_paths=("src/example.py",),
            rationale=" ",
            producer="test-model",
        )
