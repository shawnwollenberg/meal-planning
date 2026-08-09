"""Local token persistence for Phase 0. Never logs token values."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from meal_planning.kroger.models import TokenSet
from meal_planning.secure_io import write_json_atomic

logger = logging.getLogger(__name__)


class TokenStore:
    """File-backed token store with restricted file permissions."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, name: str) -> Path:
        safe = name.replace(":", "_").replace("/", "_")
        return self.data_dir / f"token_{safe}.json"

    def save(self, name: str, token: TokenSet) -> None:
        path = self._path(name)
        payload = token.model_dump(mode="json")
        write_json_atomic(path, payload, mode=0o600)
        logger.info(
            "Saved token set '%s' (has_refresh=%s, expires_in=%s)",
            name,
            bool(token.refresh_token),
            token.expires_in,
        )

    def load(self, name: str) -> TokenSet | None:
        path = self._path(name)
        if not path.exists():
            return None
        try:
            raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            return TokenSet.model_validate(raw)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            logger.warning("Failed to load token set '%s': %s", name, type(exc).__name__)
            return None

    def delete(self, name: str) -> None:
        path = self._path(name)
        if path.exists():
            path.unlink()
            logger.info("Deleted token set '%s'", name)

    def clear_all(self) -> int:
        count = 0
        for path in self.data_dir.glob("token_*.json"):
            path.unlink()
            count += 1
        logger.info("Cleared %s token file(s)", count)
        return count
