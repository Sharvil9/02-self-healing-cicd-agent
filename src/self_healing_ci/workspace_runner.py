"""Local V2.2 runner and verifier boundaries shared by workspace sessions."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import tempfile
from collections.abc import Callable
from contextlib import ExitStack, suppress
from dataclasses import replace
from pathlib import Path

from .contracts import PatchCandidate
from .engineering_session import EXECUTION_WALL_SECONDS
from .github_checkpoint import _private_parent
from .isolation import SandboxSpec, ValidationRequest, ValidationResult
from .k2_runtime import GPT_OSS_CONTEXT, GPTOSSWorkspaceSession, K2RepairSession
from .llama_model import GPT_OSS_MODEL, K2_MODEL
from .model import ModelError, _load_json
from .repair import CI_PYTEST, VALIDATION_CONTROL_SECONDS
from .repository_context import RepositoryContext
from .sandbox import DockerValidator, IsolationError
from .workspace import hashes, read_snapshot, write_snapshot

_SENTINEL = PatchCandidate("candidate snapshot", (), "controller verifier", "controller")
_ORACLE_LIMIT = 16_000


def _validate_snapshot(
    files: dict[str, bytes], revision: str, command: tuple[str, ...], remaining: float,
) -> ValidationResult:
    from .github_intake import VALIDATOR_IMAGE

    wall_seconds = min(EXECUTION_WALL_SECONDS, int(remaining - VALIDATION_CONTROL_SECONDS))
    if wall_seconds < 1:
        raise IsolationError("workspace deadline cannot reserve validation and cleanup")
    digest = hashlib.sha256(json.dumps(hashes(files), sort_keys=True).encode()).hexdigest()
    spec = SandboxSpec(
        wall_timeout_seconds=wall_seconds, cpu_timeout_seconds=10,
        memory_limit_mb=256, max_output_bytes=16_384,
    )
    with tempfile.TemporaryDirectory(prefix="project02-workspace-check-") as temporary:
        staged = Path(temporary) / "source"
        write_snapshot(files, staged)
        result = DockerValidator(staged, image=VALIDATOR_IMAGE).validate(
            ValidationRequest(f"{revision}:{digest}", _SENTINEL, (command,), spec)
        )
    if (
        result.metadata.get("image_id") != VALIDATOR_IMAGE
        or result.metadata.get("cleanup_confirmed") is not True
    ):
        raise IsolationError("pinned validation image or cleanup could not be confirmed")
    return result


def engineering_verifier(
    revision: str,
) -> Callable[[dict[str, bytes], str | None, float], ValidationResult]:
    """Build the fixed protected pytest verifier and one-file diagnostic recipe."""

    def validate(files: dict[str, bytes], test_path: str | None, remaining: float):
        command = CI_PYTEST
        if test_path is not None:
            if (
                not test_path.startswith("tests/")
                or test_path not in RepositoryContext(files).list_files()
            ):
                raise ValueError("diagnostic path must be a canonical test file")
            command = (*CI_PYTEST[:-1], CI_PYTEST[-1].replace("'tests']", repr(test_path) + "]"))
        return _validate_snapshot(files, revision, command, remaining)

    return validate


def _canonical_json(value: object) -> str:
    return json.dumps(
        value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False,
    )


def engineering_oracle(
    revision: str, path: Path,
) -> tuple[Callable[[dict[str, bytes], float], ValidationResult], str]:
    """Send only the oracle's observed-value program into the disposable sandbox."""
    with _private_parent(path) as parent:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path.name, flags, dir_fd=parent), "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) & 0o077 or info.st_nlink != 1
                or not 0 < info.st_size <= _ORACLE_LIMIT
            ):
                raise ValueError("oracle must be a bounded, owner-only regular file")
            raw = stream.read(_ORACLE_LIMIT + 1)
    if len(raw) > _ORACLE_LIMIT:
        raise ValueError("oracle exceeds its byte limit")
    data = _load_json(raw.decode())
    if not isinstance(data, dict) or set(data) != {"program", "expected"}:
        raise ValueError("oracle requires program and expected fields")
    program = data["program"]
    if (
        not isinstance(program, str) or not program.strip()
        or "\x00" in program or len(program.encode()) > 8192
    ):
        raise ValueError("oracle program exceeds its byte or text limits")
    expected = _canonical_json(data["expected"])
    oracle_sha256 = hashlib.sha256(raw).hexdigest()
    command = ("python", "-I", "-B", "-c", "import sys\nsys.path.append('/work/src')\n" + program)

    def verify(files: dict[str, bytes], remaining: float) -> ValidationResult:
        result = _validate_snapshot(files, revision, command, remaining)
        matched = False
        if result.passed:
            with suppress(TypeError, ValueError, RecursionError):
                matched = _canonical_json(_load_json(result.stdout)) == expected
        # The candidate never receives expected data. Neither observed data nor oracle
        # output appears in returned evidence, including for a failed independent run.
        return replace(
            result, passed=matched,
            exit_code=1 if result.passed and not matched else result.exit_code,
            stdout="", stderr="", metadata={
                **result.metadata, "independent_match": matched, "oracle_sha256": oracle_sha256,
            },
        )

    return verify, oracle_sha256


def run_workspace(
    repository: Path, output: Path, server: Path, artifact: Path, *,
    oracle_path: Path | None, roots: tuple[str, ...], allow_create: bool,
    allow_delete: bool, max_changed: int, turns: int, seconds: int,
    actions: int = 48, executions: int = 8, gpu_layers: int = 0,
    model: str = K2_MODEL, reasoning_effort: str = "medium",
    gpt_oss_context: int = GPT_OSS_CONTEXT, gpt_oss_device_kv: bool = True,
    direct_diagnostic: bool = False,
) -> int:
    from .candidate_workspace import WorkspacePolicy
    from .engineering_session import EngineeringLimits, run_engineering
    from .github_auto import _graceful_termination
    from .investigation_runner import LocalHistory

    policy = WorkspacePolicy(
        roots=roots, allow_create=allow_create, allow_delete=allow_delete, max_changed=max_changed,
    )
    limits = EngineeringLimits(turns=turns, seconds=seconds, tools=actions, executions=executions)
    if model not in (K2_MODEL, GPT_OSS_MODEL):
        raise ValueError("unsupported local workspace model")
    if direct_diagnostic and (
        model != GPT_OSS_MODEL or oracle_path is None or gpt_oss_context != GPT_OSS_CONTEXT
    ):
        raise ValueError("direct diagnostic requires GPT-OSS at 8K and an independent oracle")
    original = read_snapshot(repository)
    history = LocalHistory(repository, original)
    verify_independent, oracle_sha = (
        engineering_oracle(history.head, oracle_path) if oracle_path is not None else (None, None)
    )
    with _private_parent(output) as parent:
        descriptor = os.open(
            output.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
            dir_fd=parent,
        )
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        final = None
        report: dict = {}
        runtime: dict = {}
        try:
            with _graceful_termination(), ExitStack() as resources:
                session = (
                    GPTOSSWorkspaceSession(
                        resources, server, artifact, gpu_layers=gpu_layers,
                        reasoning_effort=reasoning_effort, context=gpt_oss_context,
                        device_kv=gpt_oss_device_kv,
                    ) if model == GPT_OSS_MODEL else K2RepairSession(
                        resources, server, artifact, 4096, workspace_profile=True,
                        gpu_layers=gpu_layers,
                    )
                )
                runtime = session.metadata
                report, final = run_engineering(
                    original, session, policy, engineering_verifier(history.head),
                    verify_independent=verify_independent, limits=limits,
                    commit_changes=history.changed_paths(), direct=direct_diagnostic,
                )
        except KeyboardInterrupt:
            report["outcome"] = "interrupted"
        except IsolationError:
            report.update(outcome="blocked", reason="could not confirm isolated validation")
        except ModelError as error:
            report.update(outcome="blocked", reason=str(error))
        original_preserved = False
        with suppress(OSError, ValueError, subprocess.SubprocessError):
            current = read_snapshot(repository)
            original_preserved = (
                current == original and LocalHistory(repository, current).head == history.head
            )
        if not original_preserved:
            report.update(outcome="blocked", reason="original checkout changed during evaluation")
        if report["outcome"] == "verified" and (final is None or runtime.get("reaped") is not True):
            report.update(outcome="blocked", reason="candidate or model cleanup unconfirmed")
        report.update(
            base_revision=history.head, runtime=runtime, original_preserved=original_preserved,
            original_sha256=hashes(original), independent_oracle_sha256=oracle_sha,
        )
        if final is not None and report["outcome"] == "verified":
            report["candidate_sha256"] = hashes(final)
        json.dump(report, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    print(f"Local workspace outcome: {report['outcome']}.")
    if report["outcome"] == "interrupted":
        return 130
    return 0 if report["outcome"] == "verified" else 1
