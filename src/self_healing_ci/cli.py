"""Developer-facing commands for the bounded M02 local repair loop."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from .fixture_baseline import main as run_fixture_baseline
from .model import PRIMARY_MODEL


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
    subparsers.add_parser("freeze-evaluation", help="freeze controlled M02 evaluation inputs once")
    evaluation = subparsers.add_parser(
        "evaluate", help="run real local model and Docker evaluation"
    )
    evaluation.add_argument("--model", default=PRIMARY_MODEL)
    evaluation.add_argument("--endpoint", default="http://127.0.0.1:11434")
    evaluation.add_argument("--output", type=Path, required=True)
    evaluation.add_argument(
        "--correction-only", action="store_true", help="run the separate frozen rounding probe"
    )

    args = parser.parse_args(argv)
    if args.command == "freeze-evaluation":
        from .evaluation import freeze_inputs

        freeze_inputs(Path.cwd())
        return 0
    if args.command == "evaluate":
        from .evaluation import evaluate

        verified = evaluate(
            Path.cwd(), args.output, model=args.model, endpoint=args.endpoint,
            correction_only=args.correction_only,
        )
        return 0 if verified else 1
    if args.command == "baseline-fixture":
        return run_fixture_baseline(
            [
                "--timeout-seconds",
                str(args.timeout_seconds),
            ]
        )
    parser.error(f"unsupported command: {args.command}")
    return 2
