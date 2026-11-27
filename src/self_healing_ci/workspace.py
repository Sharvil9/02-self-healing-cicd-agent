"""Bounded file snapshots; never import or execute target code in the controller."""

from __future__ import annotations

import hashlib
import stat
from pathlib import Path

EXCLUDED = frozenset({".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache"})


def read_snapshot(root: Path) -> dict[str, bytes]:
    if root.is_symlink() or not root.is_dir():
        raise ValueError("snapshot root must be a real directory")
    result: dict[str, bytes] = {}
    total = 0
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if any(part in EXCLUDED for part in relative.parts):
            continue
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            continue
        if not stat.S_ISREG(mode) or path.stat().st_nlink != 1:
            raise ValueError("links and special files are forbidden")
        if any(part.startswith(".") for part in relative.parts):
            raise ValueError("hidden files are not supported in M02 snapshots")
        if path.stat().st_size > 100_000:
            raise ValueError("file exceeds 100 KB snapshot limit")
        data = path.read_bytes()
        total += len(data)
        if total > 500_000 or len(result) >= 100:
            raise ValueError("snapshot exceeds 500 KB or 100 files")
        result[relative.as_posix()] = data
    return result


def hashes(files: dict[str, bytes]) -> dict[str, str]:
    return {path: hashlib.sha256(data).hexdigest() for path, data in files.items()}


def write_snapshot(files: dict[str, bytes], destination: Path) -> None:
    destination.mkdir()
    for name, data in files.items():
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
