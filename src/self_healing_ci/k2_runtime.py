"""Owned, bounded K2 process for the authenticated M03 repair path."""

from __future__ import annotations

import hashlib
import http.client
import json
import secrets
import socket
import subprocess
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path

from .contracts import FailureEvidence
from .llama_model import K2_MODEL, LlamaCppBackend, LlamaInfrastructureError

K2_SHA256 = "5a98a289aba5c8c99ef05c9261287f19e8f586fd679bab45b632eb86b47809bf"
K2_BYTES = 9_573_964_160
K2_CONTEXT = 8192
K2_CONTEXTS = (4096, K2_CONTEXT, 16_384)
MAX_WORKSPACE_GPU_LAYERS = 24
LLAMA_BUILD = 12823
LLAMA_VERSION = "version: 1.1.0-dev (build 12823, commit 3ab385146)"
DEFAULT_SERVER = Path.home() / ".cache/project02/llama-b12823/llama-b12823/llama-server"
DEFAULT_MODEL_FILE = Path.home() / "K2-Horizon-7B-Q8_0.gguf"


def _pressure() -> int:
    value = subprocess.check_output(
        ["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"],
        timeout=2, text=True, env={}, stderr=subprocess.DEVNULL,
    )
    level = int(value)
    if level not in (1, 2, 4):
        raise ValueError("invalid macOS memory pressure level")
    return level


def _ready(port: int, key: str) -> bool:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        connection.request("GET", "/health", headers={"Authorization": f"Bearer {key}"})
        return connection.getresponse().status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


class K2RepairSession:
    """Start inference lazily after the controller corroborates the remote failure."""

    model = K2_MODEL

    def __init__(
        self, resources: ExitStack, server: Path, artifact: Path, context: int = K2_CONTEXT,
        *,
        function_body: bool = False,
        workspace_profile: bool = False,
        gpu_layers: int = 0,
    ) -> None:
        if type(context) is not int or context not in K2_CONTEXTS:
            raise ValueError("M03 requires a previously verified K2 context")
        if (
            type(gpu_layers) is not int or not 0 <= gpu_layers <= MAX_WORKSPACE_GPU_LAYERS
            or (gpu_layers and not workspace_profile)
        ):
            raise ValueError("partial GPU offload requires the bounded workspace profile")
        self.resources = resources
        self.server = server
        self.artifact = artifact
        self.context = context
        self.function_body = function_body
        self.workspace_profile = workspace_profile
        self.gpu_layers = gpu_layers
        self.process: subprocess.Popen | None = None
        self.monitor: threading.Thread | None = None
        self.metadata: dict = {"context_tokens": context, "requests": []}
        self.stop = threading.Event()
        self.interruption: str | None = None

    def _start(self) -> None:
        try:
            server = self.server.resolve(strict=True)
            artifact = self.artifact.resolve(strict=True)
            version = subprocess.run(
                [str(server), "--version"], capture_output=True, text=True, timeout=10,
                check=True, env={}, stdin=subprocess.DEVNULL,
            )
            if LLAMA_VERSION not in (version.stdout + "\n" + version.stderr).splitlines():
                raise LlamaInfrastructureError("M03 requires the pinned llama.cpp b12823 release")
            if not artifact.is_file() or artifact.stat().st_size != K2_BYTES:
                raise LlamaInfrastructureError("M03 K2 artifact does not match its pinned size")
            with artifact.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != K2_SHA256:
                    raise LlamaInfrastructureError("M03 K2 artifact does not match its pinned hash")
            if _pressure() != 1:
                raise LlamaInfrastructureError("M03 requires normal memory pressure before loading")
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                self.port = sock.getsockname()[1]
            directory = Path(self.resources.enter_context(
                tempfile.TemporaryDirectory(prefix="self-healing-ci-k2-")
            ))
            self.key = secrets.token_urlsafe(32)
            key_file = directory / "session-key"
            key_file.touch(mode=0o600, exist_ok=False)
            key_file.write_text(self.key + "\n", encoding="ascii")
            workspace_options = (
                ["--no-kv-offload", "--no-repack", "--cache-ram", "0", "--ctx-checkpoints", "0",
                 "--no-cache-idle-slots", "--no-slots"]
                if self.workspace_profile else []
            )
            if self.workspace_profile and self.gpu_layers == 0:
                workspace_options.extend(["--device", "none"])
            self.process = subprocess.Popen(
                [
                    str(server), "--model", str(artifact), "--alias", self.model,
                    "--host", "127.0.0.1", "--port", str(self.port), "--offline", "--no-webui",
                    "--api-key-file", str(key_file), "--jinja", "--parallel", "1",
                    "--ctx-size", str(self.context),
                    "--gpu-layers", str(self.gpu_layers) if self.workspace_profile else "all",
                    "--fit", "off",
                    "--batch-size", "128" if self.workspace_profile else "512",
                    "--ubatch-size", "32" if self.workspace_profile else "64", "--no-warmup",
                    "--no-context-shift", "--flash-attn", "on", "--cache-type-k", "f16",
                    "--cache-type-v", "f16", "--reasoning-format", "deepseek",
                    "--reasoning-budget", "256" if self.workspace_profile else "1024",
                    *workspace_options,
                ],
                env={}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except (OSError, subprocess.SubprocessError, ValueError):
            raise LlamaInfrastructureError("M03 could not initialize the pinned local K2") from None
        self.metadata.update(runtime_build=LLAMA_BUILD, artifact_sha256=K2_SHA256, reaped=False)
        if self.workspace_profile:
            self.metadata.update(
                prompt_cache_mib=0, context_checkpoints=0, session_prefix_reuse=True,
                reasoning_budget=256,
                batch_size=128, microbatch_size=32, offloaded_layers=self.gpu_layers,
                memory_pressure_samples={"normal": 0, "warning": 0, "critical": 0},
            )
        self.resources.callback(self._close)
        self.monitor = threading.Thread(target=self._watch, daemon=True)
        self.monitor.start()
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and not self.stop.is_set():
            if self.process.poll() is not None:
                break
            if _ready(self.port, self.key):
                return
            self.stop.wait(0.25)
        raise LlamaInfrastructureError(self.interruption or "M03 local K2 did not become ready")

    def _watch(self) -> None:
        warnings = 0
        while not self.stop.is_set():
            try:
                level = _pressure()
            except (OSError, ValueError, subprocess.SubprocessError):
                self.interruption = "memory_sampling_failed"
                break
            warnings = warnings + 1 if level >= 2 else 0
            if self.workspace_profile:
                pressure = {1: "normal", 2: "warning", 4: "critical"}[level]
                self.metadata["memory_pressure_samples"][pressure] += 1
            if level >= 4 or warnings >= 3:
                self.interruption = "memory_pressure"
                break
            self.stop.wait(2)
        if self.interruption:
            self.stop.set()
            # A draining HTTP connection can delay graceful shutdown under pressure.
            self.process.kill()

    def _close(self) -> None:
        self.stop.set()
        if self.process.poll() is None:
            self.process.terminate()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.metadata["interruption"] = "cleanup_unconfirmed"
                raise LlamaInfrastructureError("M03 local K2 cleanup unconfirmed") from None
        if self.monitor is not None and self.monitor.ident is not None:
            self.monitor.join(timeout=3)
        self.metadata.update(reaped=True, interruption=self.interruption)

    def repair(self, evidence: FailureEvidence, sources: dict[str, str], feedback: str = ""):
        if self.process is None:
            self._start()
        if self.stop.is_set() or self.process.poll() is not None:
            raise LlamaInfrastructureError(self.interruption or "M03 local K2 exited")
        # The controller supplies feedback only after policy rejection or a red execution.
        effort, tokens, seconds = ("medium", 2048, 360) if feedback else ("low", 1536, 240)
        self.metadata["requests"].append({
            "effort": effort, "max_tokens": tokens, "deadline_seconds": seconds,
        })
        response = LlamaCppBackend(
            port=self.port, api_key=self.key, model=self.model, reasoning_effort=effort,
            max_tokens=tokens, timeout_seconds=seconds, seed=208,
            body_edits=self.function_body,
        ).repair(evidence, sources, feedback)
        if self.stop.is_set() or self.process.poll() is not None:
            raise LlamaInfrastructureError(self.interruption or "M03 local K2 exited")
        return response

    def investigate(self, request: dict, remaining: float) -> tuple[str, float]:
        deadline = time.monotonic() + remaining
        if remaining < 1:
            raise LlamaInfrastructureError("investigation deadline reached")
        if self.process is None:
            self._start()
        timeout = min(300 if self.workspace_profile else 180, deadline - time.monotonic())
        if self.stop.is_set() or self.process.poll() is not None or timeout < 1:
            raise LlamaInfrastructureError(self.interruption or "investigation deadline reached")
        if self.workspace_profile:
            # This server and its only slot are owned by one authenticated repair session.
            request = {**request, "cache_prompt": True, "id_slot": 0, "n_cache_reuse": 0}
        self.metadata["requests"].append({
            "effort": request.get("chat_template_kwargs", {}).get("reasoning_effort", "low"),
            "max_tokens": request["max_tokens"], "deadline_seconds": timeout,
        })
        reply = LlamaCppBackend(
            port=self.port, api_key=self.key, model=self.model,
            timeout_seconds=timeout, max_tokens=request["max_tokens"],
        ).request(json.dumps(request, ensure_ascii=False), timeout)
        if self.stop.is_set() or self.process.poll() is not None:
            raise LlamaInfrastructureError(self.interruption or "local K2 exited")
        return reply
