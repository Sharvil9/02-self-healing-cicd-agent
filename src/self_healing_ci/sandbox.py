"""Disposable Docker execution with effective resource controls and no host fallback."""

from __future__ import annotations

import json
import os
import selectors
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from .isolation import NetworkMode, ValidationRequest, ValidationResult
from .workspace import read_snapshot, write_snapshot


class IsolationError(RuntimeError):
    """Required isolation could not be established or cleaned up."""


def _docker(*args: str) -> str:
    try:
        result = subprocess.run(
            ["docker", *args], capture_output=True, text=True, timeout=15, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise IsolationError("Docker unavailable or control operation timed out") from error
    if result.returncode:
        raise IsolationError(f"Docker {args[0]} failed: {result.stderr[:1000]}")
    return result.stdout


class DockerValidator:
    """Execute a controller-selected command plan against a disposable snapshot."""

    def __init__(self, snapshot: Path, image: str = "self-healing-ci-validator:m02") -> None:
        self.snapshot = snapshot
        self.image = image

    def validate(self, request: ValidationRequest) -> ValidationResult:
        spec = request.sandbox
        if spec.network_mode is not NetworkMode.DENY:
            raise IsolationError("M02 implements only network=deny")
        if not 32 <= spec.memory_limit_mb <= 2048:
            raise IsolationError("M02 memory allocation must be between 32 and 2048 MB")
        if spec.wall_timeout_seconds > 180 or spec.cpu_timeout_seconds > 120:
            raise IsolationError("M02 execution limits exceed the supported maximum")
        if spec.max_output_bytes > 1_000_000:
            raise IsolationError("M02 output cap exceeds 1 MB")
        commands_json = json.dumps(request.commands)
        if len(commands_json.encode()) > 32_768 or len(request.commands) > 8:
            raise IsolationError("command plan exceeds size/count limits")
        # Read only regular bounded files; no target hooks or configuration execute here.
        files = read_snapshot(self.snapshot)
        if _docker("info", "--format", "{{.OSType}}").strip() != "linux":
            raise IsolationError("a Linux Docker engine is required")
        image_id = _docker("image", "inspect", self.image, "--format", "{{.Id}}").strip()
        name = f"self-healing-ci-{uuid.uuid4().hex}"
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="ci-validator-") as temporary:
            staged = Path(temporary) / "input"
            write_snapshot(files, staged)
            created = False
            try:
                _docker(
                    "create", "--name", name, "--pull=never", "--network=none",
                    "--read-only", "--user=65532:65532", "--cap-drop=ALL",
                    "--security-opt=no-new-privileges:true", "--pids-limit=64",
                    "--cpus=1", f"--memory={spec.memory_limit_mb}m",
                    f"--memory-swap={spec.memory_limit_mb}m",
                    "--ulimit", f"cpu={spec.cpu_timeout_seconds}:{spec.cpu_timeout_seconds + 1}",
                    "--ulimit", "nofile=128:128",
                    "--log-driver=none",
                    "--mount", f"type=bind,src={staged},dst=/input,readonly",
                    "--tmpfs", "/work:rw,noexec,nosuid,nodev,size=32m,uid=65532,gid=65532",
                    "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=16m,uid=65532,gid=65532",
                    "--workdir=/work", "--entrypoint=python",
                    image_id, "-I", "/opt/validator_runner.py", commands_json,
                )
                created = True
                configuration = json.loads(_docker("inspect", name))[0]
                self._verify_configuration(configuration, spec.memory_limit_mb)
                stdout, stderr, timed_out, output_limited, attach_exit = self._execute(
                    name, spec.wall_timeout_seconds, spec.max_output_bytes
                )
                oom_killed = None
                if timed_out:
                    exit_code = 124
                elif output_limited:
                    exit_code = 125
                else:
                    state = json.loads(_docker("inspect", name))[0]["State"]
                    exit_code = state["ExitCode"]
                    if (
                        state["Status"] != "exited"
                        or state["Running"]
                        or state.get("Error")
                        or attach_exit != exit_code
                    ):
                        raise IsolationError("Docker did not confirm a matching container exit")
                    oom_killed = state["OOMKilled"]
            finally:
                if created:
                    # The attach client is closed before contacting Docker again. Force
                    # removal works for both an active container and one that just exited.
                    try:
                        _docker("rm", "--force", name)
                    except IsolationError as error:
                        raise IsolationError(
                            f"Docker cleanup unconfirmed for {name}: {error}"
                        ) from error
        return ValidationResult(
            passed=exit_code == 0 and not timed_out and not output_limited,
            exit_code=exit_code, stdout=stdout, stderr=stderr,
            duration_seconds=time.monotonic() - started,
            timed_out=timed_out, output_limited=output_limited,
            metadata={
                "backend": "docker", "image_id": image_id, "container": name,
                "oom_killed": oom_killed, "network": "none",
                "memory_bytes": spec.memory_limit_mb * 1024 * 1024,
                "cpu_quota": 1, "cpu_seconds": spec.cpu_timeout_seconds,
                "pids_limit": 64, "root_read_only": True, "input_read_only": True,
                "user": "65532:65532", "cap_drop": ["ALL"],
                "no_new_privileges": True, "wall_seconds": spec.wall_timeout_seconds,
                "output_limit_bytes": spec.max_output_bytes, "cleanup_confirmed": True,
            },
        )

    @staticmethod
    def _verify_configuration(config: dict, memory_mb: int) -> None:
        host = config["HostConfig"]
        expected = (
            host["NetworkMode"] == "none", host["ReadonlyRootfs"],
            config["Config"]["User"] == "65532:65532",
            "ALL" in host["CapDrop"], "no-new-privileges:true" in host["SecurityOpt"],
            host["Memory"] == memory_mb * 1024 * 1024,
            host["MemorySwap"] == host["Memory"], host["NanoCpus"] == 1_000_000_000,
            host["PidsLimit"] == 64,
            len(config["Mounts"]) == 1,
            all(m["Destination"] == "/input" and not m["RW"] for m in config["Mounts"]),
        )
        if not all(expected):
            raise IsolationError("Docker did not establish every required isolation control")

    @staticmethod
    def _execute(name: str, timeout: float, limit: int) -> tuple[str, str, bool, bool, int]:
        deadline = time.monotonic() + timeout
        process = subprocess.Popen(
            ["docker", "start", "--attach", name], stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        output = {"stdout": bytearray(), "stderr": bytearray()}
        timed_out = output_limited = False
        assert process.stdout is not None and process.stderr is not None
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ, "stdout")
                selector.register(process.stderr, selectors.EVENT_READ, "stderr")
                while selector.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        timed_out = True
                        break
                    for key, _ in selector.select(min(remaining, 0.1)):
                        chunk = os.read(key.fileobj.fileno(), 8192)
                        if not chunk:
                            selector.unregister(key.fileobj)
                            continue
                        used = sum(len(value) for value in output.values())
                        output[key.data].extend(chunk[:max(0, limit - used)])
                        if used + len(chunk) > limit:
                            output_limited = True
                            break
                    if output_limited:
                        break
            if not timed_out and not output_limited:
                try:
                    process.wait(timeout=max(0, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    timed_out = True
        finally:
            try:
                if process.poll() is None:
                    process.kill()
            finally:
                process.stdout.close()
                process.stderr.close()
            try:
                attach_exit = process.wait(timeout=2)
            except subprocess.TimeoutExpired as error:
                raise IsolationError("Docker attach client could not be reaped") from error
        return (
            output["stdout"].decode("utf-8", "ignore"),
            output["stderr"].decode("utf-8", "ignore"), timed_out, output_limited,
            attach_exit,
        )
