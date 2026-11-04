"""Developer-only evidence runner for the controlled intentionally red fixture."""

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final

CONTROLLED_FIXTURE: Final = (
    Path(__file__).resolve().parents[2] / "fixtures" / "pytest-assertion-failure"
)
EXPECTED_TEST_NAME: Final = "test_total_sums_all_values"
EXPECTED_ASSERTION_MARKER: Final = "assert 11 == 10"


@dataclass(frozen=True, slots=True)
class FixtureBaselineResult:
    fixture: Path
    command: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str


class BaselineExpectationError(RuntimeError):
    """The fixture did not fail in the controlled way required by M01."""


def run_expected_failure_baseline(
    fixture: Path = CONTROLLED_FIXTURE,
    *,
    timeout_seconds: int = 30,
) -> FixtureBaselineResult:
    """Run the controlled fixture with the current dev interpreter."""

    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be positive")
    fixture_path = fixture.resolve()
    controlled_fixture = CONTROLLED_FIXTURE.resolve()
    if fixture_path != controlled_fixture:
        raise BaselineExpectationError("only the checked-in controlled fixture may be executed")
    if not fixture_path.is_dir():
        raise FileNotFoundError(f"fixture directory does not exist: {fixture_path}")

    command = (sys.executable, "-m", "pytest", "-q")
    completed = subprocess.run(
        command,
        cwd=fixture_path,
        capture_output=True,
        check=False,
        text=True,
        timeout=timeout_seconds,
    )
    return FixtureBaselineResult(
        fixture=fixture_path,
        command=command,
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )


def assert_expected_failure(
    fixture: Path = CONTROLLED_FIXTURE,
    *,
    timeout_seconds: int = 30,
) -> FixtureBaselineResult:
    """Return only if pytest really executed the intended failing assertion."""

    result = run_expected_failure_baseline(fixture, timeout_seconds=timeout_seconds)
    combined_output = f"{result.stdout}\n{result.stderr}"
    if result.returncode == 0:
        raise BaselineExpectationError("controlled fixture unexpectedly passed")
    if EXPECTED_TEST_NAME not in combined_output:
        raise BaselineExpectationError(
            "controlled fixture failed without reaching the intended assertion"
        )
    if EXPECTED_ASSERTION_MARKER not in combined_output:
        raise BaselineExpectationError(
            "controlled fixture failed without the expected off-by-one assertion"
        )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Confirm that the controlled pytest fixture remains intentionally red."
    )
    parser.add_argument("--timeout-seconds", type=int, default=30)
    args = parser.parse_args(argv)

    try:
        result = assert_expected_failure(timeout_seconds=args.timeout_seconds)
    except (
        BaselineExpectationError,
        FileNotFoundError,
        subprocess.TimeoutExpired,
        ValueError,
    ) as error:
        print(f"Fixture baseline failed: {error}", file=sys.stderr)
        return 1

    print("Expected fixture failure confirmed.")
    print(f"Command: {' '.join(result.command)}")
    print(f"Observed nonzero exit: {result.returncode}")
    print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, file=sys.stderr, end="")
    return 0
