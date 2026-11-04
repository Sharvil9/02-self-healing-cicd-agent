"""Small developer-facing commands for the M01 foundation."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from .fixture_baseline import main as run_fixture_baseline


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="self-healing-ci")
    subparsers = parser.add_subparsers(dest="command", required=True)
    baseline = subparsers.add_parser(
        "baseline-fixture",
        help="confirm that the controlled pytest fixture fails as designed",
    )
    baseline.add_argument(
        "--timeout-seconds",
        type=int,
        default=30,
        help="maximum duration for the controlled fixture command",
    )

    args = parser.parse_args(argv)
    if args.command == "baseline-fixture":
        return run_fixture_baseline(
            [
                "--timeout-seconds",
                str(args.timeout_seconds),
            ]
        )
    parser.error(f"unsupported command: {args.command}")
    return 2
