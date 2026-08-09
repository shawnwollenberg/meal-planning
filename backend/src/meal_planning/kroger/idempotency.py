"""Local idempotency ledger for cart mutations.

Kroger's public Cart API does not expose cart contents or accept client
idempotency keys. We therefore record every add attempt locally so retries
do not blindly re-POST the same mutation.

``reserve()`` is the concurrency boundary: lookup + pending claim happen under
one lock so double-clicks / overlapping requests cannot both call Kroger.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from meal_planning.kroger.models import CartItemRequest, CartRunRecord
from meal_planning.secure_io import write_json_atomic

logger = logging.getLogger(__name__)

ReserveOutcomeName = Literal[
    "reserved",
    "skipped_duplicate",
    "idempotency_conflict",
    "already_in_progress",
    "previous_failure",
]


@dataclass(frozen=True)
class ReserveOutcome:
    """Result of an atomic reserve attempt."""

    name: ReserveOutcomeName
    record: CartRunRecord


def items_fingerprint(items: list[CartItemRequest]) -> list[dict[str, Any]]:
    """Stable, order-independent representation of cart items for key binding."""
    rows = [
        {
            "upc": item.upc,
            "quantity": item.quantity,
            "modality": item.modality.value
            if hasattr(item.modality, "value")
            else str(item.modality),
        }
        for item in items
    ]
    rows.sort(key=lambda r: (r["upc"], r["modality"], r["quantity"]))
    return rows


def items_match(left: list[CartItemRequest], right: list[CartItemRequest]) -> bool:
    return items_fingerprint(left) == items_fingerprint(right)


class CartIdempotencyLedger:
    """JSON-file ledger of cart run attempts keyed by idempotency_key."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        if not self.path.exists():
            self._write({"runs": {}})

    def _read(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return raw
            return {"runs": {}}
        except (OSError, json.JSONDecodeError):
            return {"runs": {}}

    def _write(self, data: dict[str, Any]) -> None:
        # Atomic replace + 0600 so an interrupted write cannot wipe the ledger.
        write_json_atomic(self.path, data, mode=0o600)

    def _get_unlocked(self, idempotency_key: str, data: dict[str, Any]) -> CartRunRecord | None:
        raw = data.get("runs", {}).get(idempotency_key)
        if not raw:
            return None
        return CartRunRecord.model_validate(raw)

    def get(self, idempotency_key: str) -> CartRunRecord | None:
        with self._lock:
            return self._get_unlocked(idempotency_key, self._read())

    def reserve(
        self,
        *,
        idempotency_key: str,
        items: list[CartItemRequest],
        force: bool = False,
        cart_run_id: str | None = None,
    ) -> ReserveOutcome:
        """Atomically look up a key and claim it as pending when allowed.

        Under one lock:
        - success + same items → skipped_duplicate (no new write)
        - success + different items → idempotency_conflict
        - pending + same items → already_in_progress (blocks concurrent doubles)
        - pending + different items → idempotency_conflict
        - failed → previous_failure (manual review or force required)
        - missing / force → write pending and return reserved
        """
        with self._lock:
            data = self._read()
            existing = self._get_unlocked(idempotency_key, data)

            if existing is not None and not force:
                if existing.status == "success":
                    if items_match(existing.items, items):
                        return ReserveOutcome("skipped_duplicate", existing)
                    return ReserveOutcome("idempotency_conflict", existing)
                if existing.status == "pending":
                    if items_match(existing.items, items):
                        return ReserveOutcome("already_in_progress", existing)
                    return ReserveOutcome("idempotency_conflict", existing)
                if existing.status == "failed":
                    if items_match(existing.items, items):
                        return ReserveOutcome("previous_failure", existing)
                    return ReserveOutcome("idempotency_conflict", existing)

            pending = CartRunRecord(
                cart_run_id=cart_run_id or str(uuid.uuid4()),
                idempotency_key=idempotency_key,
                items=items,
                status="pending",
                message="Submitting to Kroger",
            )
            data.setdefault("runs", {})[idempotency_key] = pending.model_dump(mode="json")
            self._write(data)
            logger.info(
                "Reserved cart run id=%s key=%s",
                pending.cart_run_id,
                idempotency_key,
            )
            return ReserveOutcome("reserved", pending)

    def save(self, record: CartRunRecord) -> None:
        with self._lock:
            data = self._read()
            data.setdefault("runs", {})[record.idempotency_key] = record.model_dump(
                mode="json"
            )
            self._write(data)
        logger.info(
            "Recorded cart run id=%s key=%s status=%s",
            record.cart_run_id,
            record.idempotency_key,
            record.status,
        )

    def list_recent(self, limit: int = 20) -> list[CartRunRecord]:
        with self._lock:
            data = self._read()
            runs = [
                CartRunRecord.model_validate(v) for v in data.get("runs", {}).values()
            ]
        runs.sort(key=lambda r: r.created_at or datetime.now(UTC), reverse=True)
        return runs[:limit]

    def clear(self) -> None:
        with self._lock:
            self._write({"runs": {}})
