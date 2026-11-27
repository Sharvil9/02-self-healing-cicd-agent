import pytest

from self_healing_ci.workspace import read_snapshot


def test_snapshot_refuses_symlinks_and_oversized_files(tmp_path):
    (tmp_path / "link").symlink_to("/etc/passwd")
    with pytest.raises(ValueError, match="links"):
        read_snapshot(tmp_path)
    (tmp_path / "link").unlink()
    (tmp_path / "large").write_bytes(b"x" * 100_001)
    with pytest.raises(ValueError, match="100 KB"):
        read_snapshot(tmp_path)


def test_snapshot_omits_git_venv_and_cache(tmp_path):
    for name in (".git", ".venv", "__pycache__"):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "ignored").write_text("must not copy")
    (tmp_path / "safe.py").write_text("value = 1\n")
    assert read_snapshot(tmp_path) == {"safe.py": b"value = 1\n"}
