"""Cart add + local idempotency ledger tests."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
import respx

from meal_planning.kroger.errors import KrogerAPIError
from meal_planning.kroger.idempotency import CartIdempotencyLedger
from meal_planning.kroger.models import CartItemRequest, FulfillmentModality
from meal_planning.kroger.service import KrogerService


def _seed_user_token(service: KrogerService, mock_api: respx.MockRouter) -> None:
    mock_api.post("/v1/connect/oauth2/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "user-access",
                "refresh_token": "user-refresh",
                "token_type": "bearer",
                "expires_in": 1800,
                "scope": "cart.basic:write",
            },
        )
    )
    started = service.begin_oauth()
    service.complete_oauth(code="code", state=started["state"])


def test_add_to_cart_success_and_idempotent_retry(
    service: KrogerService, mock_api: respx.MockRouter
) -> None:
    _seed_user_token(service, mock_api)
    cart_route = mock_api.put("/v1/cart/add").mock(
        return_value=httpx.Response(204)
    )

    items = [
        CartItemRequest(
            upc="0001111041700", quantity=1, modality=FulfillmentModality.PICKUP
        )
    ]
    key = "test-key-001"

    first = service.add_to_cart(items, idempotency_key=key)
    assert first.status == "success"
    assert first.http_status == 204
    assert first.verified is False  # public API cannot verify cart contents
    assert cart_route.call_count == 1

    # Retry with same key + same items must NOT call Kroger again
    second = service.add_to_cart(items, idempotency_key=key)
    assert second.status == "skipped_duplicate"
    assert cart_route.call_count == 1

    # Same key + different items is a conflict (still no Kroger call)
    other_items = [
        CartItemRequest(
            upc="0001111049999", quantity=2, modality=FulfillmentModality.DELIVERY
        )
    ]
    conflict = service.add_to_cart(other_items, idempotency_key=key)
    assert conflict.status == "idempotency_conflict"
    assert conflict.prior_items is not None
    assert cart_route.call_count == 1

    # Force can re-add (documented risk)
    third = service.add_to_cart(items, idempotency_key=key, force=True)
    assert third.status == "success"
    assert cart_route.call_count == 2


def test_add_to_cart_failure_recorded(
    service: KrogerService, mock_api: respx.MockRouter
) -> None:
    _seed_user_token(service, mock_api)
    mock_api.put("/v1/cart/add").mock(
        return_value=httpx.Response(400, json={"error": "invalid upc"})
    )
    items = [
        CartItemRequest(
            upc="bad", quantity=1, modality=FulfillmentModality.PICKUP
        )
    ]
    with pytest.raises(KrogerAPIError) as exc:
        service.add_to_cart(items, idempotency_key="fail-key")
    assert exc.value.status_code == 400
    runs = service.list_cart_runs()
    assert any(r.idempotency_key == "fail-key" and r.status == "failed" for r in runs)

    # The same key cannot automatically replay an ambiguous prior attempt.
    second = service.add_to_cart(items, idempotency_key="fail-key")
    assert second.status == "previous_failure"


def test_rate_limit_diagnostics(
    service: KrogerService, mock_api: respx.MockRouter
) -> None:
    from meal_planning.kroger.errors import KrogerRateLimitError

    _seed_user_token(service, mock_api)
    mock_api.put("/v1/cart/add").mock(
        return_value=httpx.Response(
            429,
            json={"error": "rate_limit"},
            headers={"Retry-After": "30"},
        )
    )
    items = [
        CartItemRequest(
            upc="0001111041700", quantity=1, modality=FulfillmentModality.PICKUP
        )
    ]
    with pytest.raises(KrogerRateLimitError) as exc:
        service.add_to_cart(items, idempotency_key="rl-key")
    assert exc.value.retry_after == "30"
    diag = exc.value.diagnostic()
    assert diag["status_code"] == 429


def test_reserve_is_atomic_against_overlapping_claims(tmp_path: Path) -> None:
    """Lookup + pending write under one lock: only one claim wins."""
    ledger = CartIdempotencyLedger(tmp_path / "cart_idempotency.json")
    items = [
        CartItemRequest(
            upc="0001111041700", quantity=1, modality=FulfillmentModality.PICKUP
        )
    ]
    barrier = threading.Barrier(2)
    outcomes: list[str] = []
    lock = threading.Lock()

    def claim() -> None:
        barrier.wait()
        result = ledger.reserve(idempotency_key="race-key", items=items)
        with lock:
            outcomes.append(result.name)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = [pool.submit(claim), pool.submit(claim)]
        for fut in futs:
            fut.result(timeout=5)

    assert sorted(outcomes) == ["already_in_progress", "reserved"]


def test_overlapping_add_to_cart_only_hits_kroger_once(
    service: KrogerService, mock_api: respx.MockRouter
) -> None:
    """Double-click style overlap: second request must not call Kroger."""
    _seed_user_token(service, mock_api)
    started = threading.Event()
    release = threading.Event()

    def slow_add(request: httpx.Request) -> httpx.Response:
        started.set()
        # Hold the first request long enough for a concurrent caller to race.
        if not release.wait(timeout=2):
            raise RuntimeError("test timed out waiting for release")
        return httpx.Response(204)

    cart_route = mock_api.put("/v1/cart/add").mock(side_effect=slow_add)
    items = [
        CartItemRequest(
            upc="0001111041700", quantity=1, modality=FulfillmentModality.PICKUP
        )
    ]
    key = "overlap-key"
    results: list[str] = []
    results_lock = threading.Lock()

    def run_add() -> None:
        result = service.add_to_cart(items, idempotency_key=key)
        with results_lock:
            results.append(result.status)

    t1 = threading.Thread(target=run_add)
    t2 = threading.Thread(target=run_add)
    t1.start()
    assert started.wait(timeout=2), "first Kroger call never started"
    t2.start()
    # Give the second thread time to hit reserve while first is in-flight.
    time.sleep(0.15)
    release.set()
    t1.join(timeout=5)
    t2.join(timeout=5)

    assert sorted(results) == ["already_in_progress", "success"]
    assert cart_route.call_count == 1
