"""Developer-facing commands for local evaluation and manual CI intake."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from .fixture_baseline import main as run_fixture_baseline
from .k2_runtime import (
    DEFAULT_GPT_OSS_FILE,
    DEFAULT_MODEL_FILE,
    DEFAULT_SERVER,
    GPT_OSS_CONTEXT,
    GPT_OSS_CONTEXTS,
    K2_CONTEXT,
    K2_CONTEXTS,
    MAX_WORKSPACE_GPU_LAYERS,
)
from .llama_model import GPT_OSS_MODEL, K2_MODEL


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
    inspect = subparsers.add_parser(
        "investigate", help="investigate an authorized local Python checkout and verify a repair"
    )
    inspect.add_argument("repository", type=Path)
    inspect.add_argument("--output", type=Path, required=True)
    inspect.add_argument("--llama-server", type=Path, default=DEFAULT_SERVER)
    inspect.add_argument("--model-file", type=Path, default=DEFAULT_MODEL_FILE)
    inspect.add_argument("--context-tokens", type=int, choices=K2_CONTEXTS, default=K2_CONTEXT)
    inspect.add_argument("--actions", type=int, default=16)
    inspect.add_argument("--seconds", type=int, default=900)
    inspect.add_argument("--diagnostics", type=int, default=2)
    inspect.add_argument("--native-probe", action="store_true")
    inspect.add_argument("--fixed-context", action="store_true")
    engineer = subparsers.add_parser(
        "engineer", help="run a model-directed, isolated revisioned workspace",
    )
    engineer.add_argument("repository", type=Path)
    engineer.add_argument("--output", type=Path, required=True)
    engineer.add_argument("--oracle", type=Path)
    engineer.add_argument("--llama-server", type=Path, default=DEFAULT_SERVER)
    engineer.add_argument("--model", choices=(K2_MODEL, GPT_OSS_MODEL), default=K2_MODEL)
    engineer.add_argument("--model-file", type=Path, help="local pinned GGUF for the chosen model")
    engineer.add_argument("--reasoning-effort", choices=("low", "medium", "high"),
                          help="GPT-OSS Harmony effort (default: medium)")
    engineer.add_argument("--context-tokens", type=int, choices=GPT_OSS_CONTEXTS,
                          help="GPT-OSS context (default: 8192)")
    engineer.add_argument("--kv-cache", choices=("host", "device"),
                          help="GPT-OSS KV cache location with GPU offload (default: device)")
    engineer.add_argument("--direct-diagnostic", action="store_true",
                          help="test direct repair with GPT-OSS at 8K and a private oracle")
    engineer.add_argument("--actions", type=int, default=48, help="maximum dispatched tool actions")
    engineer.add_argument("--executions", type=int, default=8, help="maximum isolated executions")
    engineer.add_argument(
        "--gpu-layers", type=int, choices=range(MAX_WORKSPACE_GPU_LAYERS + 1),
        help="Metal layers (default: 0 for K2, 24 for GPT-OSS)",
    )
    evaluation = subparsers.add_parser(
        "evaluate", help="run a historical Ollama-contract evaluation with an explicit model"
    )
    evaluation.add_argument("--model", required=True)
    evaluation.add_argument("--endpoint", default="http://127.0.0.1:11434")
    evaluation.add_argument("--output", type=Path, required=True)
    evaluation.add_argument(
        "--correction-only", action="store_true", help="run the separate frozen rounding probe"
    )
    github = subparsers.add_parser(
        "repair-github", help="attempt an isolated K2 repair for an authorized failed GitHub run"
    )
    github.add_argument("--expected-attempt", type=int, help="approved queued run attempt")
    github.add_argument("--expected-run-head", help="approved queued run commit SHA")
    publish = subparsers.add_parser(
        "publish-github", help="verify a repair and publish an authorized pull request"
    )
    publish.add_argument("--expected-head", required=True, help="approved failed commit SHA")
    publish.add_argument("--base-branch", help="explicitly approved base branch")
    checkpoint = publish.add_mutually_exclusive_group()
    checkpoint.add_argument(
        "--save-candidate", type=Path, help="new owner-only patch checkpoint outside the checkout"
    )
    checkpoint.add_argument(
        "--resume-candidate", type=Path, help="revalidate a saved patch without model inference"
    )
    for command in (github, publish):
        command.add_argument("repository", help="approved repository in OWNER/REPO form")
        command.add_argument("run_id", type=int, help="numeric GitHub Actions workflow run ID")
        command.add_argument("--workflow-path", default=".github/workflows/ci.yml")
        command.add_argument(
            "--workflow-sha256", required=True, help="SHA-256 of the reviewed workflow"
        )
        command.add_argument("--job-name", default="pytest")
        command.add_argument("--step-name", default="Run pytest")
        command.add_argument("--llama-server", type=Path, default=DEFAULT_SERVER)
        command.add_argument("--model-file", type=Path, default=DEFAULT_MODEL_FILE)
        command.add_argument("--context-tokens", type=int, choices=K2_CONTEXTS, default=K2_CONTEXT)
        command.add_argument("--output", type=Path, required=True, help="new metadata-only report")

    watch = subparsers.add_parser(
        "watch-github", help="queue failed pushes for an approved workflow without remote writes",
    )
    watch.add_argument("repository", help="approved repository in OWNER/REPO form")
    watch.add_argument("workflow_id", type=int, help="approved numeric GitHub workflow ID")
    watch.add_argument("--workflow-path", default=".github/workflows/ci.yml")
    watch.add_argument("--workflow-sha256", required=True, help="SHA-256 of the reviewed workflow")
    watch.add_argument("--state-file", type=Path, required=True, help="private SQLite queue file")
    watch.add_argument("--scans", type=int, default=1)
    watch.add_argument("--poll-seconds", type=int, default=10)

    auto = subparsers.add_parser(
        "auto-github", help="discover, verify, and publish repairs for an approved branch",
    )
    auto.add_argument("repository", help="approved repository in OWNER/REPO form")
    auto.add_argument("workflow_id", type=int, help="approved numeric GitHub workflow ID")
    auto.add_argument("--base-branch", required=True)
    auto.add_argument("--workflow-path", default=".github/workflows/ci.yml")
    auto.add_argument("--workflow-sha256", required=True, help="SHA-256 of the reviewed workflow")
    auto.add_argument("--job-name", default="pytest")
    auto.add_argument("--step-name", default="Run pytest")
    auto.add_argument("--state-file", type=Path, required=True, help="private SQLite queue file")
    auto.add_argument("--scans", type=int, default=1)
    auto.add_argument("--poll-seconds", type=int, default=10)
    auto.add_argument("--max-jobs", type=int, default=1)
    for command in (github, publish, auto):
        command.add_argument(
            "--allow-function", action="append", default=[], metavar="PATH:NAME",
            help="authorize edits in an existing top-level Python function body",
        )
        command.add_argument(
            "--investigate", action="store_true", help="enable model-selected tools",
        )
        command.add_argument("--investigation-actions", type=int, default=16)
        command.add_argument("--investigation-seconds", type=int, default=900)
    for command in (engineer, github, publish, auto):
        command.add_argument("--write-root", action="append", default=[], metavar="SRC_PREFIX/")
        command.add_argument("--allow-create", action="store_true")
        command.add_argument("--allow-delete", action="store_true")
        command.add_argument("--max-changed", type=int, default=12)
        command.add_argument("--turns", type=int, default=18)
        command.add_argument("--seconds", type=int, default=900)
    for command in (github, publish, auto):
        command.add_argument("--workspace-oracle", type=Path, help="private verification oracle")

    args = parser.parse_args(argv)
    if args.command == "engineer":
        from .workspace_runner import run_workspace

        if not args.write_root:
            parser.error("engineer requires an explicit --write-root")
        using_gpt_oss = args.model == GPT_OSS_MODEL
        if not using_gpt_oss and args.reasoning_effort is not None:
            parser.error("--reasoning-effort requires the GPT-OSS workspace model")
        if not using_gpt_oss and (args.context_tokens is not None or args.kv_cache is not None):
            parser.error("--context-tokens and --kv-cache require the GPT-OSS workspace model")
        if args.direct_diagnostic and (
            not using_gpt_oss or args.oracle is None or args.context_tokens == 4096
        ):
            parser.error("--direct-diagnostic requires GPT-OSS at 8K and --oracle")
        default_artifact = DEFAULT_GPT_OSS_FILE if using_gpt_oss else DEFAULT_MODEL_FILE
        default_layers = MAX_WORKSPACE_GPU_LAYERS if using_gpt_oss else 0
        artifact = args.model_file or default_artifact
        gpu_layers = args.gpu_layers if args.gpu_layers is not None else default_layers
        return run_workspace(
            args.repository, args.output, args.llama_server, artifact,
            oracle_path=args.oracle, roots=tuple(args.write_root), allow_create=args.allow_create,
            allow_delete=args.allow_delete, max_changed=args.max_changed,
            turns=args.turns, seconds=args.seconds, actions=args.actions,
            executions=args.executions, gpu_layers=gpu_layers, model=args.model,
            reasoning_effort=args.reasoning_effort or "medium",
            gpt_oss_context=args.context_tokens or GPT_OSS_CONTEXT,
            gpt_oss_device_kv=args.kv_cache != "host",
            direct_diagnostic=args.direct_diagnostic,
        )
    workspace = None
    if args.command in {"repair-github", "publish-github", "auto-github"}:
        if args.write_root:
            from .candidate_workspace import WorkspacePolicy
            from .engineering_session import EngineeringLimits, WorkspaceOptions
            from .workspace_runner import engineering_oracle

            try:
                policy = WorkspacePolicy(
                    tuple(args.write_root), args.allow_create, args.allow_delete,
                    args.max_changed,
                )
                limits = EngineeringLimits(turns=args.turns, seconds=args.seconds)
                oracle_hash = (
                    engineering_oracle("workspace-profile", args.workspace_oracle)[1]
                    if args.workspace_oracle is not None else None
                )
                workspace = WorkspaceOptions(policy, limits, args.workspace_oracle, oracle_hash)
            except (OSError, RuntimeError, ValueError) as error:
                parser.error(str(error))
            if args.command in {"publish-github", "auto-github"} and not workspace.oracle_sha256:
                parser.error("workspace publication requires a private --workspace-oracle")
        elif args.allow_create or args.allow_delete or args.workspace_oracle is not None:
            parser.error("workspace permissions require --write-root")
    investigation = None
    if getattr(args, "investigate", False):
        from .investigation import InvestigationLimits

        try:
            investigation = InvestigationLimits(
                args.investigation_actions, args.investigation_seconds,
            )
        except ValueError as error:
            parser.error(str(error))
    if args.command == "investigate":
        from .investigation_runner import run_investigation

        return run_investigation(
            args.repository, args.output, args.llama_server, args.model_file,
            actions=args.actions, seconds=args.seconds, diagnostics=args.diagnostics,
            native_probe=args.native_probe, fixed_context=args.fixed_context,
            context=args.context_tokens,
        )
    if args.command in {"repair-github", "publish-github"}:
        from .github_intake import repair_github

        return repair_github(
            args.repository, args.run_id, workflow_path=args.workflow_path,
            workflow_sha256=args.workflow_sha256, job_name=args.job_name,
            step_name=args.step_name, output=args.output,
            server=args.llama_server, artifact=args.model_file, context=args.context_tokens,
            expected_head=getattr(args, "expected_head", None),
            save_candidate=getattr(args, "save_candidate", None),
            resume_candidate=getattr(args, "resume_candidate", None),
            allow_functions=getattr(args, "allow_function", ()),
            expected_attempt=getattr(args, "expected_attempt", None),
            expected_run_head=getattr(args, "expected_run_head", None),
            base_branch=getattr(args, "base_branch", None),
            investigation=investigation,
            workspace=workspace,
        )
    if args.command == "auto-github":
        from .github_auto import auto_github

        return auto_github(
            args.repository, args.workflow_id, workflow_path=args.workflow_path,
            workflow_sha256=args.workflow_sha256, job_name=args.job_name,
            step_name=args.step_name, base_branch=args.base_branch,
            state=args.state_file, scans=args.scans, poll_seconds=args.poll_seconds,
            max_jobs=args.max_jobs, allow_functions=args.allow_function,
            investigation=investigation,
            workspace=workspace,
        )
    if args.command == "watch-github":
        from .github_watch import watch_github

        return watch_github(
            args.repository, args.workflow_id, workflow_path=args.workflow_path,
            workflow_sha256=args.workflow_sha256, state=args.state_file,
            scans=args.scans, poll_seconds=args.poll_seconds,
        )
    if args.command == "freeze-evaluation":
        from .evaluation import freeze_inputs

        freeze_inputs(Path.cwd())
        return 0
    if args.command == "evaluate":
        from .evaluation import evaluate
        from .model import PRIMARY_MODEL

        known_distill = PRIMARY_MODEL.partition(":")[0]
        if args.model.casefold().split("/")[-1].partition(":")[0] == known_distill:
            parser.error("the recorded DeepSeek artifact is Qwen-derived")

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
