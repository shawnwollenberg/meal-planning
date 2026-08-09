"""Settings / data-dir resolution tests."""

from __future__ import annotations

from pathlib import Path

from meal_planning.config import BACKEND_ROOT, DEFAULT_DATA_DIR, resolve_data_dir


def test_default_data_dir_is_backend_dot_data() -> None:
    assert DEFAULT_DATA_DIR == BACKEND_ROOT / ".data"
    assert resolve_data_dir(None) == DEFAULT_DATA_DIR
    assert resolve_data_dir("") == DEFAULT_DATA_DIR


def test_relative_dot_data_resolves_under_backend() -> None:
    assert resolve_data_dir(".data") == (BACKEND_ROOT / ".data").resolve()


def test_backend_prefixed_path_resolves_from_repo_root() -> None:
    # Even if process cwd is backend/, this must not become backend/backend/.data
    resolved = resolve_data_dir("backend/.data")
    assert resolved == (BACKEND_ROOT / ".data").resolve()
    assert "backend/backend" not in str(resolved).replace("\\", "/")


def test_absolute_path_preserved(tmp_path: Path) -> None:
    target = tmp_path / "custom"
    assert resolve_data_dir(target) == target
