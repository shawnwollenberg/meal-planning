"""HTTP-level tests for the Phase 0 spike FastAPI app."""

from __future__ import annotations

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from meal_planning.config import Settings
from meal_planning.kroger.client import KrogerClient
from meal_planning.kroger.idempotency import CartIdempotencyLedger
from meal_planning.kroger.service import KrogerService
from meal_planning.kroger.token_store import TokenStore
from meal_planning.spike.app import create_app


@pytest.fixture
def spike_client(settings: Settings, data_dir, mock_api: respx.MockRouter) -> TestClient:
    app = create_app(settings)
    client = KrogerClient(
        client_id=settings.kroger_client_id,
        client_secret=settings.kroger_client_secret,
        redirect_uri=settings.kroger_redirect_uri,
        base_url=settings.kroger_api_base_url,
        token_store=TokenStore(data_dir),
    )
    app.state.service = KrogerService(
        settings,
        client=client,
        ledger=CartIdempotencyLedger(data_dir / "cart_idempotency.json"),
        oauth_state_path=data_dir / "oauth_state.json",
    )
    return TestClient(app)


def test_health(spike_client: TestClient) -> None:
    res = spike_client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_status(spike_client: TestClient) -> None:
    res = spike_client.get("/api/status")
    assert res.status_code == 200
    body = res.json()
    assert body["credentials_configured"] is True
    assert body["user_authenticated"] is False


def test_index_served(spike_client: TestClient) -> None:
    res = spike_client.get("/")
    assert res.status_code == 200
    assert "Recipe box" in res.text


def test_locations_endpoint(
    spike_client: TestClient,
    mock_api: respx.MockRouter,
    sample_locations: dict,
) -> None:
    mock_api.post("/v1/connect/oauth2/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "c",
                "token_type": "bearer",
                "expires_in": 1800,
                "scope": "product.compact",
            },
        )
    )
    mock_api.get("/v1/locations").mock(
        return_value=httpx.Response(200, json=sample_locations)
    )
    res = spike_client.get("/api/locations?zip_code=45202")
    assert res.status_code == 200
    assert res.json()["count"] == 1


def test_cart_add_requires_auth(spike_client: TestClient) -> None:
    res = spike_client.post(
        "/api/cart/add",
        json={
            "items": [{"upc": "0001111041700", "quantity": 1, "modality": "PICKUP"}],
            "idempotency_key": "k1",
        },
    )
    assert res.status_code == 401
    assert spike_client.get("/api/cart/runs").json()["count"] == 0


def test_phase1_recipe_plan_and_shopping_workflow(spike_client: TestClient) -> None:
    recipe = spike_client.post(
        "/api/recipes",
        json={
            "title": "Pasta",
            "servings": 2,
            "ingredients": [
                {"name": "Pasta", "quantity": 8, "unit": "oz"},
                {
                    "name": "Olive Oil",
                    "quantity": 1,
                    "unit": "tbsp",
                    "check_at_home": True,
                },
            ],
        },
    )
    assert recipe.status_code == 201
    recipe_id = recipe.json()["id"]

    plan = spike_client.post(
        "/api/meal-plans",
        json={
            "week_start": "2026-08-10",
            "entries": [
                {
                    "recipe_id": recipe_id,
                    "planned_servings": 4,
                    "planned_date": "2026-08-12",
                }
            ],
        },
    )
    assert plan.status_code == 201
    plan_id = plan.json()["id"]
    assert plan.json()["entries"][0]["planned_date"] == "2026-08-12"
    items = spike_client.get(f"/api/meal-plans/{plan_id}/shopping-list").json()["items"]
    pasta = next(item for item in items if item["normalized_name"] == "pasta")
    oil = next(item for item in items if item["normalized_name"] == "olive oil")
    assert pasta["quantity"] == 16

    assert spike_client.patch(
        f"/api/shopping-items/{oil['id']}/status", json={"status": "already_have"}
    ).status_code == 200
    assert spike_client.put(
        f"/api/shopping-items/{pasta['id']}/product",
        json={
            "upc": "12345",
            "description": "Pasta box",
            "package_quantity": 2,
            "remember": True,
        },
    ).status_code == 200

    prepared = spike_client.post(
        f"/api/meal-plans/{plan_id}/cart/prepare", json={"modality": "PICKUP"}
    )
    assert prepared.status_code == 200
    assert prepared.json()["ready"] is True
    assert prepared.json()["items"][0]["upc"] == "12345"
    assert prepared.json()["items"][0]["quantity"] == 2

    forged = spike_client.patch(
        f"/api/shopping-items/{pasta['id']}/status",
        json={"status": "added_to_cart"},
    )
    assert forged.status_code == 422
    repeated = spike_client.post(
        f"/api/meal-plans/{plan_id}/cart/prepare", json={"modality": "PICKUP"}
    )
    assert repeated.json()["idempotency_key"] == prepared.json()["idempotency_key"]

    delivery = spike_client.post(
        f"/api/meal-plans/{plan_id}/cart/prepare", json={"modality": "DELIVERY"}
    )
    assert delivery.json()["idempotency_key"] != prepared.json()["idempotency_key"]

    backup = spike_client.get("/api/export")
    assert backup.status_code == 200
    assert backup.json()["format"] == "meal-planning-export-v1"
    assert "attachment" in backup.headers["content-disposition"]
