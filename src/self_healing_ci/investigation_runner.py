"""Private local evidence runner for fixed-context and model-directed repair."""

from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
from contextlib import ExitStack
from pathlib import Path

from .github_auto import _graceful_termination
from .github_checkpoint import _private_parent
from .github_gateway import _KNOWN_CREDENTIAL
from .github_intake import VALIDATOR_IMAGE
from .investigation import InvestigationLimits, Investigator
from .k2_runtime import K2RepairSession
from .repair import repair_repository
from .state import RepairBudget
from .workspace import read_snapshot


class LocalHistory:
    """Inspect a local HEAD and parent without executing checkout code or diff drivers."""

    def __init__(self, root: Path, snapshot: dict[str, bytes]) -> None:
        self.root = root.resolve()
        self.snapshot = snapshot
        if Path(os.fsdecode(self._git("rev-parse", "--show-toplevel").rstrip())) != self.root:
            raise ValueError("investigation requires an explicit Git repository root")
        self.head = self._git("rev-parse", "--verify", "HEAD").decode().strip()
        if not re.fullmatch(r"[0-9a-f]{40}", self.head):
            raise ValueError("expected a SHA-1 Git HEAD")

    def _git(self, *args: str) -> bytes:
        return subprocess.run(
            ["/usr/bin/git", "--no-pager", "--no-replace-objects", "-C", str(self.root), *args],
            capture_output=True, check=True, timeout=4,
            env={"PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1",
                 "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0",
                 "GIT_NO_LAZY_FETCH": "1"},
        ).stdout

    def _blob(self, revision: str, path: str) -> bytes:
        spec = f"{revision}:{path}"
        if int(self._git("cat-file", "-s", spec)) > 8192:
            raise ValueError("git blob exceeds investigation limit")
        return self._git("cat-file", "blob", spec)

    def changed_paths(self) -> tuple[str, ...]:
        """Return snapshot paths changed against a sole parent, without reading its content."""
        try:
            parentage = self._git("rev-list", "--parents", "-n", "1", self.head, "--").split()
            if len(parentage) != 2 or not re.fullmatch(rb"[0-9a-f]{40}", parentage[1]):
                return ()
            changed = self._git(
                "diff-tree", "--no-commit-id", "--no-ext-diff", "--no-renames", "--name-only",
                "-r", "-z", os.fsdecode(parentage[1]), self.head, "--",
                *(f":(literal){path}" for path in self.snapshot),
            )
        except subprocess.SubprocessError:
            return ()
        paths = {os.fsdecode(path) for path in changed.split(b"\0")}
        return tuple(sorted(paths & self.snapshot.keys()))

    def __call__(self, path: str | None) -> object:
        try:
            if path is None:
                commits = self._git("log", "--format=%H", "-n", "8", self.head, "--")
                return commits.decode().splitlines()
            current = self._blob(self.head, path)
            if current != self.snapshot[path]:
                return {"available": False, "reason": "snapshot is not the committed version"}
            old = self._blob(self.head + "^", path)
            if _KNOWN_CREDENTIAL.search(old):
                return {"available": False, "reason": "possible credential in parent blob"}
            return "".join(difflib.unified_diff(
                old.decode().splitlines(True), current.decode().splitlines(True),
                fromfile="parent/" + path, tofile="head/" + path, n=2,
            ))
        except (subprocess.SubprocessError, ValueError):
            return {"available": False, "reason": "parent diff unavailable within bounds"}


def run_investigation(
    repository: Path, output: Path, server: Path, artifact: Path,
    *, actions: int, seconds: int, diagnostics: int, native_probe: bool, fixed_context: bool,
    context: int,
) -> int:
    with _private_parent(output) as parent:
        fd = os.open(output.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=parent)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        limits = InvestigationLimits(actions, seconds, diagnostics)
        snapshot = read_snapshot(repository)
        if any(_KNOWN_CREDENTIAL.search(data) for data in snapshot.values()):
            raise ValueError("possible credential in investigation snapshot")
        history = LocalHistory(repository, snapshot)
        with ExitStack() as resources:
            session = K2RepairSession(resources, server, artifact, context)
            model = session if fixed_context else Investigator(
                session, limits, history=history, native_probe=native_probe,
            )
            try:
                with _graceful_termination():
                    report = repair_repository(
                        repository, model, image=VALIDATOR_IMAGE, local_pytest=True,
                        budget=RepairBudget(2, 2, 8) if fixed_context else RepairBudget(3, 3, 14),
                    )
            except KeyboardInterrupt:
                report = {"outcome": "interrupted"}
                if isinstance(model, Investigator):
                    report["investigation"] = {"events": model.events, "native": model.native}
        report.update(runtime=session.metadata, revision=history.head,
                      mode="fixed_context" if fixed_context else "investigation")
        # Local reports intentionally retain the model-selected evidence and candidate.
        json.dump(report, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    print(f"Local {report['mode']} outcome: {report['outcome']}.")
    if report["outcome"] == "interrupted":
        return 130
    return 0 if report["outcome"] == "verified" else 1
