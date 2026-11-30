"""Strict unified-diff admission and application without executing target code.

The caller must provide a private, disposable snapshot with no concurrent writers.
All paths and hunks are checked before any file is replaced. A rejected candidate
cannot partially apply. An I/O failure requires discarding the entire snapshot.
"""

from __future__ import annotations

import ast
import copy
import os
import re
import stat
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .contracts import PatchCandidate
from .policy import PatchSafetyPolicy

MAX_FILE_BYTES = 128_000
_HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: .*)?")
_INDEX = re.compile(r"index [0-9a-f]{7,64}\.\.[0-9a-f]{7,64}(?: 100644)?")
_PATH = re.compile(r"src/[A-Za-z0-9_.\-/]+\.py")


class PatchRejected(ValueError):
    """The candidate cannot be safely or exactly applied under the M02 policy."""


_PURE_BUILTINS = frozenset({"abs", "all", "any", "len", "max", "min", "round", "sum"})


@dataclass(frozen=True)
class _Hunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    body: tuple[str, ...]


@dataclass(frozen=True)
class _FilePatch:
    path: str
    hunks: tuple[_Hunk, ...]


def candidate_paths(candidate: PatchCandidate) -> tuple[str, ...]:
    """Parse the complete diff and verify its actual paths against declarations."""

    return tuple(item.path for item in _parse(candidate))


def _validate_source_path(path: str) -> None:
    if not _PATH.fullmatch(path) or any(part in {"", ".", ".."} for part in path.split("/")):
        raise PatchRejected(f"only canonical Python source paths are permitted: {path!r}")
    parts = path.lower().split("/")
    if any(part.startswith(".") or part in {"tests", "test", "fixtures"} for part in parts):
        raise PatchRejected(f"protected source path: {path}")
    if (
        parts[-1] == "conftest.py"
        or parts[-1].startswith("test_")
        or parts[-1].endswith("_test.py")
    ):
        raise PatchRejected(f"test files cannot be changed: {path}")


def _parse(candidate: PatchCandidate) -> tuple[_FilePatch, ...]:
    try:
        decision = PatchSafetyPolicy().evaluate(candidate)
    except (TypeError, AttributeError, UnicodeError) as error:
        raise PatchRejected("invalid candidate field types or text encoding") from error
    if not decision.approved:
        raise PatchRejected("; ".join(decision.reasons))
    patch = candidate.patch
    if "\r" in patch or "\x00" in patch or not patch.endswith("\n"):
        raise PatchRejected("diff must be NUL-free LF text ending with a newline")
    lines = patch.splitlines(keepends=True)
    files: list[_FilePatch] = []
    position = 0
    while position < len(lines):
        git_header = None
        if lines[position].startswith("diff --git "):
            git_header = lines[position].rstrip("\n")
            position += 1
            if position < len(lines) and _INDEX.fullmatch(lines[position].rstrip("\n")):
                position += 1
        if position + 1 >= len(lines) or not lines[position].startswith("--- a/"):
            raise PatchRejected("expected old-file header; unsupported metadata or trailing text")
        path = lines[position][6:].removesuffix("\n")
        _validate_source_path(path)
        if lines[position + 1] != f"+++ b/{path}\n":
            raise PatchRejected("old and new paths must be identical; no adds, deletes, or renames")
        if git_header is not None and git_header != f"diff --git a/{path} b/{path}":
            raise PatchRejected("diff --git header disagrees with file headers")
        if path in {item.path for item in files}:
            raise PatchRejected("duplicate file diff")
        position += 2
        hunks: list[_Hunk] = []
        while position < len(lines) and lines[position].startswith("@@"):
            match = _HUNK.fullmatch(lines[position].removesuffix("\n"))
            if match is None:
                raise PatchRejected("malformed hunk header")
            old_start, old_count, new_start, new_count = (
                int(value) if value is not None else 1 for value in match.groups()
            )
            if (old_count and old_start == 0) or (new_count and new_start == 0):
                raise PatchRejected("nonempty hunk ranges must start at line one or later")
            position += 1
            old_seen = new_seen = 0
            body: list[str] = []
            while old_seen < old_count or new_seen < new_count:
                if position >= len(lines):
                    raise PatchRejected("truncated hunk")
                line = lines[position]
                if line[0] not in {" ", "+", "-"}:
                    raise PatchRejected(
                        "invalid hunk line; no missing-newline markers are supported"
                    )
                old_seen += line[0] in {" ", "-"}
                new_seen += line[0] in {" ", "+"}
                if old_seen > old_count or new_seen > new_count:
                    raise PatchRejected("hunk line counts disagree with header")
                body.append(line)
                position += 1
            if not any(line.startswith(("+", "-")) for line in body):
                raise PatchRejected("hunk contains no edit")
            hunks.append(_Hunk(old_start, old_count, new_start, new_count, tuple(body)))
        if not hunks:
            raise PatchRejected("file diff contains no hunks")
        files.append(_FilePatch(path, tuple(hunks)))
    if {item.path for item in files} != set(candidate.changed_paths):
        raise PatchRejected("actual diff paths do not equal declared changed paths")
    return tuple(files)


def _read_source(snapshot: Path, relative: str) -> tuple[Path, str, int]:
    path = snapshot
    for part in relative.split("/"):
        path /= part
        if path.is_symlink():
            raise PatchRejected(f"symlink paths cannot be edited: {relative}")
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise PatchRejected("target must be an existing regular file with one hard link")
            if info.st_size > MAX_FILE_BYTES:
                raise PatchRejected("source file exceeds byte limit")
            raw = stream.read(MAX_FILE_BYTES + 1)
            if len(raw) > MAX_FILE_BYTES:
                raise PatchRejected("source file exceeds byte limit")
            text = raw.decode("utf-8")
    except (OSError, UnicodeError) as error:
        raise PatchRejected(f"cannot read safe UTF-8 source file: {relative}") from error
    if "\x00" in text or "\r" in text or (text and not text.endswith("\n")):
        raise PatchRejected("source must be NUL-free UTF-8 LF text with a final newline")
    return path, text, stat.S_IMODE(info.st_mode)


def _apply_hunks(original: str, hunks: tuple[_Hunk, ...]) -> str:
    lines = original.splitlines(keepends=True)
    output: list[str] = []
    cursor = 0
    for hunk in hunks:
        start = hunk.old_start - (1 if hunk.old_count else 0)
        if start < cursor or start > len(lines):
            raise PatchRejected("overlapping or out-of-range old hunk position")
        output.extend(lines[cursor:start])
        expected_new_start = len(output) + (1 if hunk.new_count else 0)
        if hunk.new_start != expected_new_start:
            raise PatchRejected("new hunk position disagrees with preceding edits")
        cursor = start
        for item in hunk.body:
            marker, content = item[0], item[1:]
            if marker in {" ", "-"}:
                if cursor >= len(lines) or lines[cursor] != content:
                    raise PatchRejected("hunk does not match source exactly")
                cursor += 1
            if marker in {" ", "+"}:
                output.append(content)
    output.extend(lines[cursor:])
    result = "".join(output)
    if result == original or not result:
        raise PatchRejected("patch must change a file and cannot empty it")
    if len(result.encode("utf-8")) > MAX_FILE_BYTES:
        raise PatchRejected("result file exceeds byte limit")
    return result


def _prepared_changes(
    snapshot: Path, candidate: PatchCandidate
) -> list[tuple[Path, str, str, int]]:
    parsed = _parse(candidate)
    if snapshot.is_symlink() or not snapshot.is_dir():
        raise PatchRejected("snapshot must be a real private directory")
    root = snapshot.resolve(strict=True)
    changes: list[tuple[Path, str, str, int]] = []
    for item in parsed:
        path, original, mode = _read_source(root, item.path)
        changes.append((path, original, _apply_hunks(original, item.hunks), mode))
    return changes


def _return_values(tree: ast.AST) -> list[ast.expr]:
    return [node.value for node in ast.walk(tree) if isinstance(node, ast.Return) and node.value]


def _return_value_ranges(source: str, tree: ast.AST) -> list[tuple[int, int]]:
    """Return UTF-8 byte spans for each existing return expression."""

    encoded = source.encode("utf-8")
    line_starts = [0]
    line_starts.extend(index + 1 for index, byte in enumerate(encoded) if byte == ord("\n"))
    ranges: list[tuple[int, int]] = []
    try:
        for node in ast.walk(tree):
            if not isinstance(node, ast.Return) or node.value is None:
                continue
            value = node.value
            start = line_starts[value.lineno - 1] + value.col_offset
            end = line_starts[value.end_lineno - 1] + value.end_col_offset
            if not 0 <= start < end <= len(encoded):
                raise PatchRejected("cannot locate a return expression in source text")
            ranges.append((start, end))
    except (AttributeError, IndexError) as error:
        raise PatchRejected("cannot locate a return expression in source text") from error
    return sorted(ranges)


def _source_outside_return_values(source: str, tree: ast.AST) -> tuple[bytes, ...]:
    """Split source around return-expression spans without a marker collision."""

    encoded = source.encode("utf-8")
    cursor = 0
    segments: list[bytes] = []
    for start, end in _return_value_ranges(source, tree):
        if start < cursor:
            raise PatchRejected("overlapping return-expression source spans")
        segments.append(encoded[cursor:start])
        cursor = end
    segments.append(encoded[cursor:])
    return tuple(segments)


class _ReturnValueMarker(ast.NodeTransformer):
    def visit_Return(self, node: ast.Return) -> ast.Return:
        replacement = ast.copy_location(
            ast.Constant(value="M02_RETURN_EXPRESSION"),
            node.value if node.value is not None else node,
        )
        return ast.copy_location(ast.Return(value=replacement), node)


def _function_parameters(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.update(argument.arg for argument in node.args.posonlyargs)
            names.update(argument.arg for argument in node.args.args)
            names.update(argument.arg for argument in node.args.kwonlyargs)
            if node.args.vararg:
                names.add(node.args.vararg.arg)
            if node.args.kwarg:
                names.add(node.args.kwarg.arg)
    return names


def _is_pure_expression(expression: ast.expr, parameters: set[str]) -> bool:
    """Allow a narrow, reviewable expression grammar for controlled M02 repairs."""

    if isinstance(expression, ast.Constant):
        return type(expression.value) in {int, float, str, bool, type(None)}
    if isinstance(expression, ast.Name):
        return expression.id in parameters
    if isinstance(expression, ast.UnaryOp):
        return isinstance(expression.op, (ast.UAdd, ast.USub, ast.Not)) and _is_pure_expression(
            expression.operand, parameters
        )
    if isinstance(expression, ast.BinOp):
        return isinstance(
            expression.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod)
        ) and _is_pure_expression(expression.left, parameters) and _is_pure_expression(
            expression.right, parameters
        )
    if isinstance(expression, ast.BoolOp):
        return isinstance(expression.op, (ast.And, ast.Or)) and all(
            _is_pure_expression(value, parameters) for value in expression.values
        )
    if isinstance(expression, ast.Compare):
        return all(
            isinstance(operator, (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE))
            for operator in expression.ops
        ) and _is_pure_expression(expression.left, parameters) and all(
            _is_pure_expression(comparator, parameters) for comparator in expression.comparators
        )
    if isinstance(expression, (ast.Tuple, ast.List)):
        return all(_is_pure_expression(element, parameters) for element in expression.elts)
    if isinstance(expression, ast.Call):
        return (
            isinstance(expression.func, ast.Name)
            and expression.func.id in _PURE_BUILTINS
            and not expression.keywords
            and all(_is_pure_expression(argument, parameters) for argument in expression.args)
        )
    return False


def _validate_m02_return_scope(original: str, replacement: str) -> None:
    try:
        old_tree = ast.parse(original)
        new_tree = ast.parse(replacement)
    except SyntaxError as error:
        raise PatchRejected("candidate source must remain valid Python") from error
    old_values = _return_values(old_tree)
    new_values = _return_values(new_tree)
    old_shape = ast.dump(
        _ReturnValueMarker().visit(copy.deepcopy(old_tree)), include_attributes=False
    )
    new_shape = ast.dump(
        _ReturnValueMarker().visit(copy.deepcopy(new_tree)), include_attributes=False
    )
    if old_shape != new_shape:
        raise PatchRejected("M02 permits only existing function return-expression changes")
    if _source_outside_return_values(original, old_tree) != _source_outside_return_values(
        replacement, new_tree
    ):
        raise PatchRejected("M02 permits textual changes only inside existing return expressions")
    if len(old_values) != len(new_values) or not old_values:
        raise PatchRejected("M02 requires at least one unchanged-position return expression")
    changed = [
        (old, new)
        for old, new in zip(old_values, new_values, strict=True)
        if ast.dump(old, include_attributes=False) != ast.dump(new, include_attributes=False)
    ]
    if not changed:
        raise PatchRejected("M02 candidate does not make a semantic return-expression change")
    parameters = _function_parameters(new_tree)
    local_names: dict[ast.expr, set[str]] = {}
    for function in ast.walk(old_tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        external = {
            name for node in ast.walk(function) if isinstance(node, (ast.Global, ast.Nonlocal))
            for name in node.names
        }
        assigned: set[str] = set()
        for statement in function.body:
            if isinstance(statement, ast.Assign):
                assigned.update(target.id for target in statement.targets
                                if isinstance(target, ast.Name))
            elif isinstance(statement, ast.Delete):
                assigned.clear()
            elif isinstance(statement, ast.Return) and statement.value is not None:
                local_names[statement.value] = (assigned - external) & {
                    node.id for node in ast.walk(statement.value)
                    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
                }
    for old, new in changed:
        if not _is_pure_expression(new, parameters | local_names.get(old, set())):
            raise PatchRejected("M02 return expression is outside the permitted pure subset")


def _write_changes(changes: list[tuple[Path, str, str, int]]) -> None:
    for path, _, replacement, mode in changes:
        descriptor, temporary_name = tempfile.mkstemp(prefix=".candidate-", dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(replacement.encode("utf-8"))
                os.fchmod(stream.fileno(), mode & 0o777)
            os.replace(temporary_name, path)
        finally:
            Path(temporary_name).unlink(missing_ok=True)


def apply_candidate(snapshot: Path, candidate: PatchCandidate) -> None:
    """Apply an exact permitted diff to a private disposable snapshot.

    No Git executable, hook, target import, build step, or shell is invoked. All
    candidate validation completes before writes; I/O failures discard the snapshot.
    """

    _write_changes(_prepared_changes(snapshot, candidate))


def apply_repair_candidate(snapshot: Path, candidate: PatchCandidate) -> None:
    """Apply the narrower M02 repair subset after validating all candidate bytes."""

    changes = _prepared_changes(snapshot, candidate)
    for _, original, replacement, _ in changes:
        _validate_m02_return_scope(original, replacement)
    _write_changes(changes)


_PILOT_STATEMENTS = (ast.Assign, ast.For, ast.If, ast.Return, ast.Continue, ast.Break)
_PILOT_EXPRESSIONS = (
    ast.Name, ast.Constant, ast.List, ast.Tuple, ast.Dict, ast.Subscript, ast.Slice,
    ast.BinOp, ast.UnaryOp, ast.Compare, ast.BoolOp, ast.IfExp, ast.Call,
)
_PILOT_OPERATORS = (
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod,
    ast.UAdd, ast.USub, ast.Not, ast.And, ast.Or,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn, ast.Is, ast.IsNot,
)
_PILOT_BUILTINS = _PURE_BUILTINS | {"range", "sorted"}


def _pilot_statements(function: ast.FunctionDef) -> list[ast.stmt]:
    if ast.get_docstring(function) is not None:
        return function.body[1:]
    return function.body


def _pilot_regions(source: str, allowed: frozenset[str]):
    tree = ast.parse(source)
    encoded = source.encode()
    starts = [0]
    starts.extend(index + 1 for index, byte in enumerate(encoded) if byte == ord("\n"))
    outside = []
    bodies = {}
    cursor = 0
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef) or node.name not in allowed:
            continue
        body = _pilot_statements(node)
        if node.name in bodies or not body or node.decorator_list:
            raise PatchRejected("pilot scope requires unique undecorated function bodies")
        start = starts[body[0].lineno - 1]
        end = starts[body[-1].end_lineno - 1] + body[-1].end_col_offset
        if encoded[start:start + body[0].col_offset].strip():
            raise PatchRejected("pilot function body must start on its own line")
        outside.append(encoded[cursor:start])
        bodies[node.name] = (node, body)
        cursor = end
    return (*outside, encoded[cursor:]), bodies


def _validate_pilot_body(function: ast.FunctionDef, statements: list[ast.stmt]) -> None:
    body = ast.Module(body=statements, type_ignores=[])
    parameters = _function_parameters(ast.Module(body=[function], type_ignores=[]))
    locals_ = parameters | {
        node.id for node in ast.walk(body)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
    }
    if any(name.startswith("__") or name in _PILOT_BUILTINS for name in locals_):
        raise PatchRejected("pilot function has a reserved local name")
    calls = set()
    for node in ast.walk(body):
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _PILOT_BUILTINS:
                raise PatchRejected("pilot function may call only approved pure builtins")
            if node.keywords:
                raise PatchRejected("pilot builtin calls require positional arguments")
            calls.add(node.func)
        if isinstance(node, ast.Name) and node not in calls and node.id not in locals_:
            raise PatchRejected("pilot function may read only local names")
        if isinstance(node, ast.Constant) and type(node.value) not in (
            int, float, str, bool, type(None)
        ):
            raise PatchRejected("pilot function contains an unsupported literal")
        if isinstance(node, ast.Subscript) and not isinstance(node.ctx, ast.Load):
            raise PatchRejected("pilot function may modify only local variable bindings")
        if isinstance(node, ast.Dict) and None in node.keys:
            raise PatchRejected("pilot function does not permit dictionary unpacking")
        if isinstance(node, (ast.Tuple, ast.List)) and not isinstance(node.ctx, ast.Load):
            raise PatchRejected("pilot function requires simple assignment targets")
        if not isinstance(
            node,
            (
                ast.Module, ast.Load, ast.Store,
                *_PILOT_STATEMENTS, *_PILOT_EXPRESSIONS, *_PILOT_OPERATORS,
            ),
        ):
            raise PatchRejected(f"pilot function contains unsupported {type(node).__name__}")


def apply_pilot_candidate(
    snapshot: Path, candidate: PatchCandidate, allowed_functions: Mapping[str, frozenset[str]]
) -> None:
    """Admit bounded pure function-body edits only in manifest-authorized files."""
    changes = _prepared_changes(snapshot, candidate)
    for path, original, replacement, _ in changes:
        relative = path.relative_to(snapshot.resolve()).as_posix()
        allowed = allowed_functions.get(relative, frozenset())
        if not allowed:
            raise PatchRejected(f"file has no authorized pilot function bodies: {relative}")
        try:
            before, old_bodies = _pilot_regions(original, allowed)
            after, new_bodies = _pilot_regions(replacement, allowed)
        except SyntaxError as error:
            raise PatchRejected("pilot candidate must remain valid Python") from error
        if before != after or set(old_bodies) != allowed or set(new_bodies) != allowed:
            raise PatchRejected("pilot candidate changed bytes outside authorized function bodies")
        semantic_change = False
        for name, (function, body) in new_bodies.items():
            old = ast.Module(body=old_bodies[name][1], type_ignores=[])
            new = ast.Module(body=body, type_ignores=[])
            if ast.dump(old) != ast.dump(new):
                _validate_pilot_body(function, body)
                semantic_change = True
        if not semantic_change:
            raise PatchRejected("pilot candidate must change function behavior")
    _write_changes(changes)
