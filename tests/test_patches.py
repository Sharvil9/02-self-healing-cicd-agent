"""Exercise real patch application; no target code is executed by these tests."""

from __future__ import annotations

import difflib
import os
from pathlib import Path

import pytest

from self_healing_ci.contracts import PatchCandidate
from self_healing_ci.patches import (
    MAX_FILE_BYTES,
    PatchRejected,
    apply_candidate,
    apply_pilot_candidate,
    apply_repair_candidate,
    candidate_paths,
)


def _candidate(patch: str, paths: tuple[str, ...] = ("src/app.py",)) -> PatchCandidate:
    return PatchCandidate(patch, paths, "Controlled parser test", "unit-test")


def _diff(old: str, new: str, path: str = "src/app.py", *, context: int = 3) -> str:
    return "".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
            n=context,
        )
    )


@pytest.fixture
def snapshot(tmp_path: Path) -> Path:
    root = tmp_path / "snapshot"
    (root / "src").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "src/app.py").write_text("value = 1\n", encoding="utf-8")
    (root / "src/unrelated.py").write_text("unrelated = True\n", encoding="utf-8")
    (root / "tests/test_app.py").write_text("# protected test\n", encoding="utf-8")
    (root / "pyproject.toml").write_text("# protected configuration\n", encoding="utf-8")
    return root


def _contents(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def test_repair_can_retain_an_existing_local_operand(snapshot):
    old = "def quote(value):\n    adjustment = normalized(value)\n    return value + adjustment\n"
    new = old.replace("value + adjustment", "value - adjustment")
    (snapshot / "src/app.py").write_text(old)
    before = _contents(snapshot)
    apply_repair_candidate(snapshot, _candidate(_diff(old, new)))
    assert _contents(snapshot) == {**before, "src/app.py": new.encode()}


@pytest.mark.parametrize(
    "old,new",
    [
        ("def f(x):\n    y = x\n    return x\n", "def f(x):\n    y = x\n    return y\n"),
        ("def f(x):\n    return x + y\n", "def f(x):\n    return x - y\n"),
        (
            "def f(x):\n    global y\n    y = x\n    return x + y\n",
            "def f(x):\n    global y\n    y = x\n    return x - y\n",
        ),
    ],
)
def test_return_scope_does_not_add_local_or_enable_global_names(snapshot, old, new):
    (snapshot / "src/app.py").write_text(old)
    before = _contents(snapshot)
    with pytest.raises(PatchRejected, match="pure subset"):
        apply_repair_candidate(snapshot, _candidate(_diff(old, new)))
    assert _contents(snapshot) == before


@pytest.mark.parametrize(("comparison", "identity"), [("==", "is"), ("!=", "is not")])
def test_admits_identity_check_in_an_authorized_function_body(snapshot, comparison, identity):
    old = f"def is_configured(value):\n    return value {comparison} None\n"
    new = f"def is_configured(value):\n    return value {identity} None\n"
    (snapshot / "src/app.py").write_text(old)
    before = _contents(snapshot)
    apply_pilot_candidate(
        snapshot, _candidate(_diff(old, new)), {"src/app.py": frozenset({"is_configured"})},
    )
    assert _contents(snapshot) == {**before, "src/app.py": new.encode()}


def test_exact_patch_changes_only_declared_source(snapshot: Path) -> None:
    before = _contents(snapshot)
    old, new = "value = 1\n", "value = 2\n"
    candidate = _candidate(
        "diff --git a/src/app.py b/src/app.py\n"
        "index 1111111..2222222 100644\n" + _diff(old, new)
    )

    assert candidate_paths(candidate) == ("src/app.py",)
    apply_candidate(snapshot, candidate)

    expected = {**before, "src/app.py": new.encode()}
    assert _contents(snapshot) == expected
    assert not list(snapshot.rglob(".candidate-*"))


def test_multiple_hunks_with_insertions_and_deletions(snapshot: Path) -> None:
    old = "".join(f"value_{index} = {index}\n" for index in range(20))
    lines = old.splitlines(keepends=True)
    lines[1:2] = ["value_1 = 100\n", "inserted = True\n"]
    lines[16:18] = []
    new = "".join(lines)
    (snapshot / "src/app.py").write_text(old, encoding="utf-8")
    diff = _diff(old, new, context=1)
    assert diff.count("@@ -") == 2

    apply_candidate(snapshot, _candidate(diff))

    assert (snapshot / "src/app.py").read_text(encoding="utf-8") == new


@pytest.mark.parametrize(
    "path",
    [
        "../outside.py",
        "/tmp/outside.py",
        "src/../tests/test_app.py",
        "src//app.py",
        r"src\app.py",
        "tests/test_app.py",
        ".github/workflows/check.py",
        "pyproject.toml",
        "src/tests/check.py",
        "src/test/check.py",
        "src/test_app.py",
        "src/app_test.py",
        "src/conftest.py",
        "src/.hidden.py",
        "src/data.json",
    ],
)
def test_protected_and_noncanonical_paths_are_rejected(snapshot: Path, path: str) -> None:
    before = _contents(snapshot)

    with pytest.raises(PatchRejected):
        apply_candidate(snapshot, _candidate(_diff("value = 1\n", "value = 2\n", path), (path,)))

    assert _contents(snapshot) == before


def test_declared_source_cannot_conceal_test_edit(snapshot: Path) -> None:
    before = _contents(snapshot)
    hidden_test_patch = _diff("# protected test\n", "# disabled\n", "tests/test_app.py")

    with pytest.raises(PatchRejected):
        apply_candidate(snapshot, _candidate(hidden_test_patch))

    assert _contents(snapshot) == before


def test_actual_file_list_must_equal_declared_paths(snapshot: Path) -> None:
    patch = _diff("value = 1\n", "value = 2\n")
    with pytest.raises(PatchRejected, match="actual diff paths"):
        apply_candidate(snapshot, _candidate(patch, ("src/app.py", "src/unrelated.py")))


@pytest.mark.parametrize(
    "patch",
    [
        "--- /dev/null\n+++ b/src/app.py\n@@ -0,0 +1 @@\n+value = 2\n",
        "--- a/src/app.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-value = 1\n",
        "--- a/src/app.py\n+++ b/src/renamed.py\n@@ -1 +1 @@\n-value = 1\n+value = 2\n",
        "diff --git a/src/unrelated.py b/src/unrelated.py\n"
        "--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +1 @@\n-value = 1\n+value = 2\n",
        "diff --git a/src/app.py b/src/app.py\nold mode 100644\nnew mode 100755\n",
        "GIT binary patch\nliteral 0\n",
        "--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +1 @@\n-value = 1\n+value = 2\n"
        "untrusted trailing instructions\n",
        "--- a/src/app.py\n+++ b/src/app.py\n@@ -1,2 +1,2 @@\n-value = 1\n+value = 2\n",
        "--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +1 @@\n value = 1\n",
        "--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +1 @@\n-value = 1\n+value = 2",
    ],
)
def test_unsupported_or_malformed_diff_is_rejected_without_changes(
    snapshot: Path, patch: str
) -> None:
    before = _contents(snapshot)

    with pytest.raises(PatchRejected):
        apply_candidate(snapshot, _candidate(patch))

    assert _contents(snapshot) == before


def test_source_context_must_match_exactly(snapshot: Path) -> None:
    before = _contents(snapshot)
    with pytest.raises(PatchRejected, match="does not match source exactly"):
        apply_candidate(snapshot, _candidate(_diff("value = 999\n", "value = 2\n")))
    assert _contents(snapshot) == before


def test_rejecting_later_file_does_not_apply_first_file(snapshot: Path) -> None:
    before = _contents(snapshot)
    patch = _diff("value = 1\n", "value = 2\n") + _diff(
        "incorrect context\n", "unrelated = False\n", "src/unrelated.py"
    )

    with pytest.raises(PatchRejected, match="does not match source exactly"):
        apply_candidate(snapshot, _candidate(patch, ("src/app.py", "src/unrelated.py")))

    assert _contents(snapshot) == before


def test_hunk_new_position_and_overlap_are_checked(snapshot: Path) -> None:
    good = _diff("value = 1\n", "value = 2\n")
    with pytest.raises(PatchRejected, match="new hunk position"):
        apply_candidate(snapshot, _candidate(good.replace("+1 @@", "+2 @@")))

    repeated_hunk = good + "@@ -1 +2 @@\n-value = 1\n+value = 3\n"
    with pytest.raises(PatchRejected, match="overlapping"):
        apply_candidate(snapshot, _candidate(repeated_hunk))
    assert (snapshot / "src/app.py").read_text() == "value = 1\n"


@pytest.mark.parametrize("link_kind", ["file_symlink", "directory_symlink", "hardlink"])
def test_links_cannot_escape_snapshot(snapshot: Path, tmp_path: Path, link_kind: str) -> None:
    external = tmp_path / "external"
    external.mkdir()
    target = external / "secret.py"
    target.write_text("secret = 1\n")
    if link_kind == "directory_symlink":
        (snapshot / "src/link").symlink_to(external, target_is_directory=True)
        relative = "src/link/secret.py"
    else:
        relative = "src/link.py"
        if link_kind == "file_symlink":
            (snapshot / relative).symlink_to(target)
        else:
            os.link(target, snapshot / relative)

    with pytest.raises(PatchRejected):
        apply_candidate(
            snapshot, _candidate(_diff("secret = 1\n", "secret = 2\n", relative), (relative,))
        )

    assert target.read_text() == "secret = 1\n"


def test_missing_files_cannot_be_created(snapshot: Path) -> None:
    path = "src/new.py"
    with pytest.raises(PatchRejected, match="cannot read"):
        apply_candidate(snapshot, _candidate(_diff("", "value = 2\n", path), (path,)))
    assert not (snapshot / path).exists()


@pytest.mark.parametrize("content", [b"\xff\n", b"value = 1\r\n", b"value = 1\x00\n"])
def test_invalid_source_encoding_is_rejected(snapshot: Path, content: bytes) -> None:
    (snapshot / "src/app.py").write_bytes(content)
    with pytest.raises(PatchRejected):
        apply_candidate(snapshot, _candidate(_diff("value = 1\n", "value = 2\n")))
    assert (snapshot / "src/app.py").read_bytes() == content


def test_patch_byte_limit_is_enforced_before_reading(snapshot: Path) -> None:
    with pytest.raises(PatchRejected, match="maximum byte size"):
        apply_candidate(snapshot, _candidate("x" * 20_001))


def test_source_size_limit_is_enforced(snapshot: Path) -> None:
    original = b"x" * MAX_FILE_BYTES + b"\n"
    (snapshot / "src/app.py").write_bytes(original)
    with pytest.raises(PatchRejected, match="source file exceeds"):
        apply_candidate(snapshot, _candidate(_diff("value = 1\n", "value = 2\n")))
    assert (snapshot / "src/app.py").read_bytes() == original


def test_file_cannot_be_emptied(snapshot: Path) -> None:
    with pytest.raises(PatchRejected, match="cannot empty"):
        apply_candidate(snapshot, _candidate(_diff("value = 1\n", "")))
    assert (snapshot / "src/app.py").read_text() == "value = 1\n"


def test_pure_insertion_hunks_at_file_boundaries(snapshot: Path) -> None:
    patch = (
        "--- a/src/app.py\n+++ b/src/app.py\n"
        "@@ -0,0 +1 @@\n+# beginning\n"
        "@@ -1,0 +3 @@\n+# ending\n"
    )
    apply_candidate(snapshot, _candidate(patch))
    assert (snapshot / "src/app.py").read_text() == "# beginning\nvalue = 1\n# ending\n"


def test_result_size_is_bounded_even_with_small_diff(snapshot: Path) -> None:
    original = "# padding\n" * 12_790
    (snapshot / "src/app.py").write_text(original)
    replacement = original + "#" * 1000 + "\n"
    patch = _diff(original, replacement, context=0)
    assert len(patch.encode()) < 20_000
    with pytest.raises(PatchRejected, match="result file exceeds"):
        apply_candidate(snapshot, _candidate(patch))
    assert (snapshot / "src/app.py").read_text() == original


def test_m02_scope_accepts_pure_return_expression_change(snapshot: Path) -> None:
    old = "def total(values):\n    return sum(values) + 1\n"
    new = "def total(values):\n    return sum(values)\n"
    (snapshot / "src/app.py").write_text(old)

    apply_repair_candidate(snapshot, _candidate(_diff(old, new)))

    assert (snapshot / "src/app.py").read_text() == new


def test_m02_scope_rejects_whitespace_changes_outside_return_expression(snapshot: Path) -> None:
    old = "def total(values):\n\n    return sum(values) + 1\n"
    new = "def total(values):\n    return sum(values)\n"
    (snapshot / "src/app.py").write_text(old)

    with pytest.raises(PatchRejected, match="textual changes only inside"):
        apply_repair_candidate(snapshot, _candidate(_diff(old, new)))

    assert (snapshot / "src/app.py").read_text() == old


@pytest.mark.parametrize(
    "new",
    [
        "import os\ndef total(values):\n    return sum(values)\n",
        "def total(values):\n    os._exit(0)\n    return sum(values)\n",
        "def total(values):\n    return eval('1')\n",
        "def total(values):\n    return values.__class__\n",
        "def total(values):\n    return 10 if values == [2, 3, 5] else sum(values)\n",
    ],
)
def test_m02_scope_rejects_bypass_or_special_case_expression(snapshot: Path, new: str) -> None:
    old = "def total(values):\n    return sum(values) + 1\n"
    (snapshot / "src/app.py").write_text(old)

    with pytest.raises(PatchRejected):
        apply_repair_candidate(snapshot, _candidate(_diff(old, new)))

    assert (snapshot / "src/app.py").read_text() == old
