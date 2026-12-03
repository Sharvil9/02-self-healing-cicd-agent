"""Owned llama.cpp sessions for the baseline and workspace evaluation models."""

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
from .llama_model import GPT_OSS_MODEL, K2_MODEL, LlamaCppBackend, LlamaInfrastructureError

K2_SHA256 = "5a98a289aba5c8c99ef05c9261287f19e8f586fd679bab45b632eb86b47809bf"
K2_BYTES = 9_573_964_160
K2_CONTEXT = 8192
K2_CONTEXTS = (4096, K2_CONTEXT, 16_384)
MAX_WORKSPACE_GPU_LAYERS = 24
LLAMA_BUILD = 12823
LLAMA_VERSION = "version: 1.1.0-dev (build 12823, commit 3ab385146)"
DEFAULT_SERVER = Path.home() / ".cache/project02/llama-b12823/llama-b12823/llama-server"
DEFAULT_MODEL_FILE = Path.home() / "K2-Horizon-7B-Q8_0.gguf"
GPT_OSS_REVISION = "41e8a94d15d62070b36cf4553a0250717ecf46b8"
GPT_OSS_SHA256 = "27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901"
GPT_OSS_BYTES = 12_109_566_624
GPT_OSS_CONTEXT = 8192
GPT_OSS_CONTEXTS = (4096, GPT_OSS_CONTEXT)
DEFAULT_GPT_OSS_FILE = Path.home() / ".cache/project02/gpt-oss-20b/gpt-oss-20b-MXFP4.gguf"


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


class _PinnedLlamaSession:
    """Own one loopback process and its health, memory and cleanup boundaries."""

    model: str
    reasoning_format: str
    workspace_request_seconds = 300

    def __init__(
        self, resources: ExitStack, server: Path, artifact: Path, context: int,
        *, workspace_profile: bool, gpu_layers: int, reasoning_budget: int,
        device_kv: bool = False,
    ) -> None:
        if (
            type(gpu_layers) is not int or not 0 <= gpu_layers <= MAX_WORKSPACE_GPU_LAYERS
            or (gpu_layers and not workspace_profile)
        ):
            raise ValueError("partial GPU offload requires the bounded workspace profile")
        self.resources = resources
        self.server = server
        self.artifact = artifact
        self.context = context
        self.workspace_profile = workspace_profile
        self.gpu_layers = gpu_layers
        self.device_kv = bool(device_kv and gpu_layers)
        self.reasoning_budget = reasoning_budget
        self.process: subprocess.Popen | None = None
        self.monitor: threading.Thread | None = None
        self.metadata: dict = {"context_tokens": context, "requests": []}
        self.stop = threading.Event()
        self.interruption: str | None = None

    def _artifact_pin(self) -> tuple[int, str]:
        raise NotImplementedError

    def _start(self) -> None:
        pinned_size, pinned_hash = self._artifact_pin()
        try:
            server = self.server.resolve(strict=True)
            artifact = self.artifact.resolve(strict=True)
            version = subprocess.run(
                [str(server), "--version"], capture_output=True, text=True, timeout=10,
                check=True, env={}, stdin=subprocess.DEVNULL,
            )
            if LLAMA_VERSION not in (version.stdout + "\n" + version.stderr).splitlines():
                raise LlamaInfrastructureError("inference requires pinned llama.cpp b12823")
            if not artifact.is_file() or artifact.stat().st_size != pinned_size:
                raise LlamaInfrastructureError(f"{self.model} artifact size does not match pin")
            with artifact.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != pinned_hash:
                    raise LlamaInfrastructureError(f"{self.model} artifact hash does not match pin")
            if _pressure() != 1:
                raise LlamaInfrastructureError("inference load requires normal memory pressure")
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                self.port = sock.getsockname()[1]
            directory = Path(self.resources.enter_context(
                tempfile.TemporaryDirectory(prefix="self-healing-ci-llama-")
            ))
            self.key = secrets.token_urlsafe(32)
            key_file = directory / "session-key"
            key_file.touch(mode=0o600, exist_ok=False)
            key_file.write_text(self.key + "\n", encoding="ascii")
            workspace_options = (
                ["--no-repack", "--cache-ram", "0", "--ctx-checkpoints", "0",
                 "--no-cache-idle-slots", "--no-slots"]
                if self.workspace_profile else []
            )
            if self.workspace_profile and not self.device_kv:
                workspace_options.append("--no-kv-offload")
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
                    "--cache-type-v", "f16", "--reasoning-format", self.reasoning_format,
                    "--reasoning-budget", str(self.reasoning_budget),
                    *workspace_options,
                ],
                env={}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except (OSError, subprocess.SubprocessError, ValueError):
            raise LlamaInfrastructureError(f"could not initialize pinned {self.model}") from None
        self.metadata.update(runtime_build=LLAMA_BUILD, artifact_sha256=pinned_hash, reaped=False)
        if self.workspace_profile:
            self.metadata.update(
                prompt_cache_mib=0, context_checkpoints=0, session_prefix_reuse=True,
                reasoning_budget=self.reasoning_budget,
                device_kv=self.device_kv,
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
        status = self.process.poll()
        reason = (f"{self.model} exited during startup (status {status})" if status is not None
                  else f"{self.model} did not become ready")
        raise LlamaInfrastructureError(self.interruption or reason)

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
                raise LlamaInfrastructureError("local inference cleanup unconfirmed") from None
        if self.monitor is not None and self.monitor.ident is not None:
            self.monitor.join(timeout=3)
        self.metadata.update(reaped=True, interruption=self.interruption)

    def investigate(self, request: dict, remaining: float) -> tuple[str, float]:
        deadline = time.monotonic() + remaining
        if remaining < 1:
            raise LlamaInfrastructureError("investigation deadline reached")
        if self.process is None:
            self._start()
        ceiling = self.workspace_request_seconds if self.workspace_profile else 180
        timeout = min(ceiling, deadline - time.monotonic())
        if self.stop.is_set() or self.process.poll() is not None or timeout < 1:
            raise LlamaInfrastructureError(self.interruption or "investigation deadline reached")
        if self.workspace_profile:
            # This server and its only slot are owned by one authenticated repair session.
            request = {**request, "cache_prompt": True, "id_slot": 0, "n_cache_reuse": 0}
        template_effort = request.get("chat_template_kwargs", {}).get("reasoning_effort", "low")
        request_record = {
            "effort": request.get("reasoning_effort", template_effort),
            "max_tokens": request["max_tokens"], "deadline_seconds": timeout,
        }
        if "reasoning_budget_tokens" in request:
            request_record["reasoning_budget_tokens"] = request["reasoning_budget_tokens"]
        self.metadata["requests"].append(request_record)
        try:
            reply = LlamaCppBackend(
                port=self.port, api_key=self.key, model=self.model,
                timeout_seconds=timeout, max_tokens=request["max_tokens"],
            ).request(json.dumps(request, ensure_ascii=False), timeout)
        except LlamaInfrastructureError:
            if self.interruption:
                raise LlamaInfrastructureError(self.interruption) from None
            raise
        if self.stop.is_set() or self.process.poll() is not None:
            raise LlamaInfrastructureError(self.interruption or f"local {self.model} exited")
        return reply


class K2RepairSession(_PinnedLlamaSession):
    """Historical K2 repair and workspace baseline."""

    model = K2_MODEL
    reasoning_format = "deepseek"

    def __init__(
        self, resources: ExitStack, server: Path, artifact: Path, context: int = K2_CONTEXT,
        *, function_body: bool = False, workspace_profile: bool = False, gpu_layers: int = 0,
    ) -> None:
        if type(context) is not int or context not in K2_CONTEXTS:
            raise ValueError("M03 requires a previously verified K2 context")
        super().__init__(
            resources, server, artifact, context, workspace_profile=workspace_profile,
            gpu_layers=gpu_layers, reasoning_budget=256 if workspace_profile else 1024,
        )
        self.function_body = function_body

    def _artifact_pin(self) -> tuple[int, str]:
        return K2_BYTES, K2_SHA256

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
        if self.workspace_profile:
            request = {
                "reasoning_format": self.reasoning_format,
                "chat_template_kwargs": {"reasoning_effort": "low"},
                "max_tokens": 1250, "temperature": 0.2, "seed": 208, **request,
            }
        return super().investigate(request, remaining)


class GPTOSSWorkspaceSession(_PinnedLlamaSession):
    """Use llama.cpp's Harmony template and final-channel JSON parser."""

    model = GPT_OSS_MODEL
    reasoning_format = "auto"
    workspace_request_seconds = 360

    def __init__(
        self, resources: ExitStack, server: Path, artifact: Path,
        *, gpu_layers: int = MAX_WORKSPACE_GPU_LAYERS, reasoning_effort: str = "medium",
        context: int = GPT_OSS_CONTEXT, device_kv: bool = True,
    ) -> None:
        if reasoning_effort not in ("low", "medium", "high"):
            raise ValueError("GPT-OSS reasoning effort must be low, medium, or high")
        if type(context) is not int or context not in GPT_OSS_CONTEXTS:
            raise ValueError("GPT-OSS workspace context must be 4096 or 8192 tokens")
        if type(device_kv) is not bool:
            raise ValueError("GPT-OSS KV placement must be a boolean")
        super().__init__(
            resources, server, artifact, context, workspace_profile=True,
            gpu_layers=gpu_layers, reasoning_budget=-1, device_kv=device_kv,
        )
        self.effort = reasoning_effort
        self.metadata["artifact_revision"] = GPT_OSS_REVISION

    def _artifact_pin(self) -> tuple[int, str]:
        return GPT_OSS_BYTES, GPT_OSS_SHA256

    def investigate(self, request: dict, remaining: float) -> tuple[str, float]:
        messages = [
            {"role": "developer", "content": item["content"]} if item["role"] == "system" else
            {**item, "content": item["content"].replace("<|", r"\u003c|")}
            for item in request["messages"]
        ]
        max_tokens = min(2304, self.context // 2)
        return super().investigate({
            **request, "messages": messages, "reasoning_effort": self.effort,
            "reasoning_format": self.reasoning_format, "reasoning_budget_tokens": 1400,
            "max_tokens": max_tokens, "temperature": 1.0, "top_p": 1.0, "seed": 208,
        }, remaining)
