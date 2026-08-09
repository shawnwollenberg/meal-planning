"""Crash-safer file writes and restricted permissions for local secrets."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def restrict_permissions(path: Path, mode: int = 0o600) -> None:
    """Best-effort chmod; ignored on platforms that do not support it."""
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def write_text_atomic(path: Path, text: str, *, mode: int = 0o600) -> None:
    """Write text via temp file + os.replace so readers never see a partial file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        restrict_permissions(tmp_path, mode)
        os.replace(tmp_path, path)
        # Re-apply after replace in case the target path's inode changed
        restrict_permissions(path, mode)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def write_json_atomic(path: Path, data: Any, *, mode: int = 0o600) -> None:
    """Serialize JSON and write atomically with restricted permissions."""
    text = json.dumps(data, indent=2, default=str)
    write_text_atomic(path, text, mode=mode)
