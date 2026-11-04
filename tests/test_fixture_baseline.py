from __future__ import annotations

import pytest

from self_healing_ci.fixture_baseline import (
    EXPECTED_ASSERTION_MARKER,
    EXPECTED_TEST_NAME,
    BaselineExpectationError,
    assert_expected_failure,
    run_expected_failure_baseline,
)


def test_controlled_fixture_executes_the_intended_failing_assertion() -> None:
    result = assert_expected_failure()

    assert result.returncode != 0
    assert EXPECTED_TEST_NAME in f"{result.stdout}\n{result.stderr}"
    assert EXPECTED_ASSERTION_MARKER in f"{result.stdout}\n{result.stderr}"


def test_baseline_refuses_paths_other_than_the_checked_in_fixture(tmp_path) -> None:
    with pytest.raises(BaselineExpectationError, match="only the checked-in"):
        run_expected_failure_baseline(tmp_path)
