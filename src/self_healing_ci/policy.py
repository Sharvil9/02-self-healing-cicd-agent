"""Deterministic, fail-closed patch admission policy for M01."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath

from .contracts import PatchCandidate


@dataclass(frozen=True, slots=True)
class PatchSafetyDecision:
    """The controller can proceed only when this decision is approved."""

    reasons: tuple[str, ...] = ()

    @property
    def approved(self) -> bool:
        return not self.reasons


@dataclass(frozen=True, slots=True)
class PatchSafetyPolicy:
    """Restrict M01 candidates to small application-source edits."""

    allowed_prefixes: tuple[str, ...] = ("src/",)
    protected_prefixes: tuple[str, ...] = (
        ".git/",
        ".github/",
        "docs/",
        "fixtures/",
        "tests/",
    )
    protected_files: tuple[str, ...] = (
        "AGENTS.md",
        "PLAN.md",
        "README.md",
        "SPEC.md",
        "pyproject.toml",
        "uv.lock",
    )
    max_changed_files: int = 3
    max_patch_bytes: int = 20_000

    def __post_init__(self) -> None:
        if not self.allowed_prefixes:
            raise ValueError("at least one allowed prefix is required")
        if self.max_changed_files <= 0 or self.max_patch_bytes <= 0:
            raise ValueError("patch limits must be positive")

    def evaluate(self, candidate: PatchCandidate) -> PatchSafetyDecision:
        """Check declared paths only; a future executor must verify the actual diff."""

        reasons: list[str] = []
        if len(candidate.patch.encode()) > self.max_patch_bytes:
            reasons.append("patch exceeds maximum byte size")
        if not candidate.changed_paths:
            reasons.append("candidate declares no changed paths")
        if len(candidate.changed_paths) > self.max_changed_files:
            reasons.append("candidate changes too many paths")
        if len(set(candidate.changed_paths)) != len(candidate.changed_paths):
            reasons.append("candidate declares duplicate paths")

        for raw_path in candidate.changed_paths:
            path = _normalize_relative_path(raw_path)
            if path is None:
                reasons.append(f"invalid changed path: {raw_path!r}")
                continue
            if path in self.protected_files:
                reasons.append(f"protected file: {path}")
                continue
            if any(_matches_prefix(path, prefix) for prefix in self.protected_prefixes):
                reasons.append(f"protected path: {path}")
                continue
            if not any(_matches_prefix(path, prefix) for prefix in self.allowed_prefixes):
                reasons.append(f"path is outside allowed prefixes: {path}")

        return PatchSafetyDecision(reasons=tuple(reasons))


def _normalize_relative_path(raw_path: str) -> str | None:
    if not raw_path or raw_path.startswith(("/", "\\")) or "\x00" in raw_path:
        return None
    if "\\" in raw_path:
        return None
    raw_parts = raw_path.split("/")
    if any(part in {"", ".", ".."} for part in raw_parts):
        return None
    path = PurePosixPath(raw_path)
    if path.is_absolute() or path.name == "":
        return None
    normalized = str(path)
    return normalized if normalized not in {"", "."} else None


def _matches_prefix(path: str, prefix: str) -> bool:
    normalized_prefix = prefix.rstrip("/")
    return path == normalized_prefix or path.startswith(f"{normalized_prefix}/")
