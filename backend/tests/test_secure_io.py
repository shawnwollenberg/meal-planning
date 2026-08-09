"""Atomic write / permission helpers."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

from meal_planning.secure_io import write_json_atomic, write_text_atomic


def test_write_json_atomic_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "ledger.json"
    write_json_atomic(path, {"runs": {"a": 1}}, mode=0o600)
    assert path.exists()
    assert json.loads(path.read_text()) == {"runs": {"a": 1}}
    mode = stat.S_IMODE(os.stat(path).st_mode)
    assert mode == 0o600


def test_write_text_atomic_mode(tmp_path: Path) -> None:
    path = tmp_path / "oauth_state.json"
    write_text_atomic(path, '{"state":"x"}', mode=0o600)
    mode = stat.S_IMODE(os.stat(path).st_mode)
    assert mode == 0o600
