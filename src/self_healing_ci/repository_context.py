"""Bounded Python context from an already authorized, in-memory snapshot."""

from __future__ import annotations

import ast
import re
from collections.abc import Mapping
from dataclasses import dataclass

_PYTHON_PATH = r"(?:src|tests)/(?:[A-Za-z0-9_][A-Za-z0-9_.-]*/)*[A-Za-z0-9_][A-Za-z0-9_.-]*\.py"
_PATH = re.compile(_PYTHON_PATH)
_LOCATION = re.compile(
    rf'(?<![\w./\\-])(?:/work/)?(?P<path>{_PYTHON_PATH})'
    r'(?:(?::|", line )(?P<line>[0-9]{1,7}))?'
    r'(?P<node>(?:::[A-Za-z_][A-Za-z0-9_]*){1,3})?(?=$|[\s:,."\[])'
)
_DEFINITION = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_MAX_FILES = 100
_MAX_FILE_BYTES = 100_000
_MAX_SNAPSHOT_BYTES = 500_000
_MAX_READ_BYTES = 6_000
_MAX_READ_LINES = 80
_MAX_CONTEXT_BYTES = 24_000
_MAX_LOG_CHARS = 32_768


@dataclass(frozen=True, slots=True)
class ContextExcerpt:
    path: str
    start_line: int
    end_line: int
    text: str


def _called_symbol(node: ast.AST) -> str | None:
    match node:
        case ast.Call(func=ast.Name(id=name)) | ast.Call(func=ast.Attribute(attr=name)):
            return name
        case _:
            return None


class RepositoryContext:
    """Read only canonical Python files supplied by the snapshot owner.

    Excerpts contain complete original lines, with inclusive one-based locations.
    Callers own operation and total prompt budgets across requests.
    """

    def __init__(self, snapshot: Mapping[str, bytes]) -> None:
        if len(snapshot) > _MAX_FILES:
            raise ValueError("snapshot exceeds the context file limit")
        self._lines: dict[str, tuple[str, ...]] = {}
        seen: set[str] = set()
        total = 0
        for path in sorted(snapshot):
            if len(path) > 220 or not _PATH.fullmatch(path):
                continue
            data = snapshot[path]
            if type(data) is not bytes or len(data) > _MAX_FILE_BYTES:
                raise ValueError("Python context file exceeds the snapshot file limit")
            total += len(data)
            if total > _MAX_SNAPSHOT_BYTES:
                raise ValueError("Python context exceeds the snapshot byte limit")
            if path.casefold() in seen:
                raise ValueError("case-colliding Python paths in snapshot")
            seen.add(path.casefold())
            text = data.decode("utf-8")
            if "\x00" in text or "\r" in text or (text and not text.endswith("\n")):
                raise ValueError("Python context files must be canonical UTF-8 LF source")
            self._lines[path] = tuple(line + "\n" for line in text[:-1].split("\n")) if text else ()

    def list_files(self) -> tuple[str, ...]:
        return tuple(self._lines)

    def symbols(self, name: str) -> list[dict]:
        if not name.isidentifier() or len(name) > 80:
            raise ValueError("symbol search requires a Python identifier")
        hits = []
        for path in self._lines:
            tree = self._parse(path)
            if tree:
                for node in ast.walk(tree):
                    if isinstance(node, _DEFINITION) and node.name == name:
                        hits.append({
                            "path": path, "line": node.lineno, "kind": type(node).__name__,
                        })
                        if len(hits) == 12:
                            return hits
        return hits

    def imports(self, path: str) -> list[dict]:
        if path not in self._lines:
            raise ValueError("unknown Python context path")
        tree = self._parse(path)
        if tree is None:
            return []
        result = []
        package = path.removeprefix("src/").split("/")[:-1] if path.startswith("src/") else []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [(alias.name, []) for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level > len(package):
                    continue
                prefix = package[:len(package) - node.level + 1] if node.level else []
                module = ".".join([*prefix, *([node.module] if node.module else [])])
                modules = [(module, [alias.name for alias in node.names])]
            else:
                continue
            for module, names in modules:
                candidates = {module, *(f"{module}.{name}" for name in names)}
                local = sorted(
                    filename for name in candidates for filename in (
                        "src/" + name.replace(".", "/") + ".py",
                        "src/" + name.replace(".", "/") + "/__init__.py",
                    ) if filename in self._lines
                )
                result.append({
                    "line": node.lineno, "module": module, "names": names, "local": local,
                })
                if len(result) == 12:
                    return result
        return result

    def read(
        self, path: str, start_line: int = 1, line_count: int = 40
    ) -> ContextExcerpt | None:
        """Return up to the requested line count and per-read byte limit."""
        if not isinstance(path, str) or path not in self._lines:
            raise ValueError("unknown Python context path")
        if type(start_line) is not int or start_line < 1:
            raise ValueError("context read start_line must be a positive integer")
        if type(line_count) is not int or not 1 <= line_count <= _MAX_READ_LINES:
            raise ValueError("context read line_count must be between 1 and 80")
        return self._excerpt(path, start_line, line_count, _MAX_READ_BYTES)

    def search(self, query: str) -> tuple[ContextExcerpt, ...]:
        """Find literal single-line matches within a fixed result and byte budget."""
        if (
            not isinstance(query, str) or not 1 <= len(query) <= 120
            or any(char in query for char in "\r\n\x00")
        ):
            raise ValueError("context search requires 1 to 120 characters on one line")
        hits = []
        remaining = _MAX_READ_BYTES
        for path, lines in self._lines.items():
            for number, line in enumerate(lines, 1):
                if query not in line:
                    continue
                hit = self._excerpt(path, number, 1, remaining - len(path))
                if hit is not None:
                    hits.append(hit)
                    remaining -= len(path) + len(hit.text.encode("utf-8"))
                if len(hits) == 12 or remaining == 0:
                    return tuple(hits)
        return tuple(hits)

    def select(
        self, failure_log: str, *, max_bytes: int = 12_000, max_files: int = 8,
        changed_paths: tuple[str, ...] | None = None,
    ) -> tuple[ContextExcerpt, ...]:
        """Rank failed paths, imported modules and referenced definitions first.

        The byte budget covers UTF-8 excerpt text and paths. Prompt serialization
        and message overhead belong to the caller. Supplying changed paths enables
        workspace selection, which skips unrelated files and follows local imports.
        """
        if not isinstance(failure_log, str):
            raise ValueError("context selection requires a text failure log")
        if (
            type(max_bytes) is not int or not 1 <= max_bytes <= _MAX_CONTEXT_BYTES
            or type(max_files) is not int or not 1 <= max_files <= 16
        ):
            raise ValueError("context selection exceeds permitted limits")
        locations = {}
        for location in _LOCATION.finditer(failure_log[-_MAX_LOG_CHARS:]):
            path = location["path"]
            if path in self._lines:
                number = int(location["line"] or 0)
                old_line, old_node = locations.get(path, (0, ""))
                if not 1 <= number <= len(self._lines[path]):
                    number = old_line
                locations[path] = (number, location["node"] or old_node)

        symbols: set[str] = set()
        imported: set[str] = set()
        ranking = {}
        for path, (number, node_id) in locations.items():
            tree = self._parse(path)
            if tree is not None:
                name = node_id.rsplit("::", 1)[-1]
                scope = tree
                for node in ast.walk(tree):
                    if isinstance(node, _DEFINITION) and (
                        (number and node.lineno <= number <= (node.end_lineno or node.lineno))
                        or (not number and node.name == name)
                    ):
                        scope = node
                if isinstance(scope, _DEFINITION):
                    number = number or scope.lineno
                    if path.startswith("src/"):
                        symbols.add(scope.name)
                for node in ast.walk(tree):
                    if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                        imported.add(node.module)
                        imported.update(f"{node.module}.{alias.name}" for alias in node.names)
                    elif isinstance(node, ast.Import):
                        imported.update(alias.name for alias in node.names)
                for node in ast.walk(scope):
                    if name := _called_symbol(node):
                        symbols.add(name)
            ranking[path] = (5 if changed_paths is not None else 3, number)

        direct: set[str] = set()
        indirect: set[str] = set()
        if changed_paths is not None:
            direct = {target for path in locations for item in self.imports(path)
                      for target in item["local"]}
            indirect = {target for path in direct for item in self.imports(path)
                        for target in item["local"]}

        for path in self._lines.keys() - ranking.keys():
            module = path.removeprefix("src/").removesuffix(".py").removesuffix("/__init__")
            is_imported = path.startswith("src/") and module.replace("/", ".") in imported
            is_test = path.startswith("tests/")
            tree = self._parse(path) if symbols else None
            line = next(
                (
                    node.lineno for node in ast.walk(tree)
                    if (isinstance(node, _DEFINITION) and node.name in symbols)
                    or (is_test and _called_symbol(node) in symbols)
                ),
                0,
            ) if tree is not None else 0
            priority = 2 if is_imported else int(bool(line))
            if changed_paths is not None:
                priority = (
                    4 if path in direct or is_imported else
                    3 if line else 2 if path in indirect else 0
                )
                priority = max(priority, 2 if path in changed_paths else 0)
                if not priority:
                    continue
            ranking[path] = (priority, line)

        selected: list[ContextExcerpt] = []
        remaining = max_bytes
        for path in sorted(ranking, key=lambda name: (-ranking[name][0], name)):
            number = ranking[path][1]
            budget = min(_MAX_READ_BYTES, remaining - len(path))
            if changed_paths is None:
                hit = self._excerpt(path, 1, _MAX_READ_LINES, budget)
            else:
                budget = min(700, budget)
                hit = self._excerpt(path, max(1, number - 8), 24, budget)
            if number and (hit is None or number > hit.end_line):
                hit = self._excerpt(path, max(1, number - 16), 40, budget)
                if hit is None or number > hit.end_line:
                    hit = self._excerpt(path, number, 24, budget)
            if hit is not None:
                selected.append(hit)
                remaining -= len(path) + len(hit.text.encode("utf-8"))
            if len(selected) == max_files or remaining == 0:
                break
        return tuple(selected)

    def _parse(self, path: str) -> ast.Module | None:
        try:
            return ast.parse("".join(self._lines[path]))
        except (SyntaxError, ValueError, RecursionError):
            return None

    def _excerpt(
        self, path: str, start: int, count: int, max_bytes: int
    ) -> ContextExcerpt | None:
        lines = []
        for line in self._lines[path][start - 1 : start - 1 + count]:
            max_bytes -= len(line.encode("utf-8"))
            if max_bytes < 0:
                break
            lines.append(line)
        if not lines:
            return None
        return ContextExcerpt(path, start, start + len(lines) - 1, "".join(lines))
