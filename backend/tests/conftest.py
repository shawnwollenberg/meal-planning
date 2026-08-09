"""Shared pytest fixtures for Phase 0 tests."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx

from meal_planning.config import Settings
from meal_planning.kroger.client import KrogerClient
from meal_planning.kroger.idempotency import CartIdempotencyLedger
from meal_planning.kroger.service import KrogerService
from meal_planning.kroger.token_store import TokenStore

BASE = "https://api.kroger.com"


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    d = tmp_path / "data"
    d.mkdir()
    return d


@pytest.fixture
def settings(data_dir: Path) -> Settings:
    return Settings(
        KROGER_CLIENT_ID="test-client-id",
        KROGER_CLIENT_SECRET="test-client-secret",
        KROGER_REDIRECT_URI="http://localhost:8765/oauth/callback",
        KROGER_API_BASE_URL=BASE,
        KROGER_DEFAULT_ZIP="45202",
        MEAL_PLANNING_DATA_DIR=str(data_dir),
    )


@pytest.fixture
def token_store(data_dir: Path) -> TokenStore:
    return TokenStore(data_dir)


@pytest.fixture
def mock_api() -> respx.MockRouter:
    with respx.mock(base_url=BASE, assert_all_called=False) as router:
        yield router


@pytest.fixture
def client(settings: Settings, token_store: TokenStore, mock_api: respx.MockRouter) -> KrogerClient:
    return KrogerClient(
        client_id=settings.kroger_client_id,
        client_secret=settings.kroger_client_secret,
        redirect_uri=settings.kroger_redirect_uri,
        base_url=settings.kroger_api_base_url,
        token_store=token_store,
    )


@pytest.fixture
def service(
    settings: Settings, client: KrogerClient, data_dir: Path
) -> KrogerService:
    return KrogerService(
        settings,
        client=client,
        ledger=CartIdempotencyLedger(data_dir / "cart_idempotency.json"),
        oauth_state_path=data_dir / "oauth_state.json",
    )


@pytest.fixture
def client_token_route(mock_api: respx.MockRouter) -> respx.Route:
    return mock_api.post("/v1/connect/oauth2/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "client-access-token",
                "token_type": "bearer",
                "expires_in": 1800,
                "scope": "product.compact",
            },
        )
    )


@pytest.fixture
def sample_locations() -> dict:
    return {
        "data": [
            {
                "locationId": "01400428",
                "name": "Kroger - Test Store",
                "chain": "KROGER",
                "address": {
                    "addressLine1": "123 Main St",
                    "city": "Cincinnati",
                    "state": "OH",
                    "zipCode": "45202",
                },
                "phone": "513-555-0100",
            }
        ]
    }


@pytest.fixture
def sample_products() -> dict:
    return {
        "data": [
            {
                "productId": "0001111041700",
                "upc": "0001111041700",
                "description": "Kroger® Sharp Cheddar Shredded Cheese",
                "brand": "Kroger",
                "categories": ["Dairy"],
                "images": [
                    {
                        "perspective": "front",
                        "sizes": [
                            {
                                "size": "thumbnail",
                                "url": "https://example.com/cheese.jpg",
                            }
                        ],
                    }
                ],
                "items": [
                    {
                        "itemId": "0001111041700",
                        "size": "8 oz",
                        "price": {"regular": 2.49, "promo": 1.99},
                        "fulfillment": {"inStore": True, "curbside": True},
                    }
                ],
                "aisleLocations": [{"description": "Aisle 12"}],
            }
        ]
    }


FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def location_fixture() -> dict:
    path = FIXTURES / "locations_response.json"
    if path.exists():
        return json.loads(path.read_text())
    return {}
