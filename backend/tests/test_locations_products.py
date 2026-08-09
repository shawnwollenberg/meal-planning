"""Location and product adapter tests."""

from __future__ import annotations

import httpx
import respx

from meal_planning.kroger.service import KrogerService


def test_search_locations(
    service: KrogerService,
    mock_api: respx.MockRouter,
    client_token_route: respx.Route,
    sample_locations: dict,
) -> None:
    mock_api.get("/v1/locations").mock(
        return_value=httpx.Response(200, json=sample_locations)
    )
    locs = service.search_locations(zip_code="45202", limit=5)
    assert len(locs) == 1
    assert locs[0].location_id == "01400428"
    assert "Main St" in locs[0].display_address()
    assert client_token_route.called


def test_search_products_matching_fields(
    service: KrogerService,
    mock_api: respx.MockRouter,
    client_token_route: respx.Route,
    sample_products: dict,
) -> None:
    mock_api.get("/v1/products").mock(
        return_value=httpx.Response(200, json=sample_products)
    )
    products = service.search_products(
        term="shredded cheddar", location_id="01400428", limit=5
    )
    assert len(products) == 1
    ui = products[0].matching_ui_fields()
    assert ui["upc"] == "0001111041700"
    assert ui["description"]
    assert ui["brand"] == "Kroger"
    assert ui["size"] == "8 oz"
    assert ui["price_regular"] == 2.49
    assert ui["price_promo"] == 1.99
    assert ui["thumbnail_url"]
    assert ui["aisle_locations"]
    # Fields needed for matching UI are present
    for key in (
        "product_id",
        "upc",
        "description",
        "brand",
        "size",
        "price_regular",
        "thumbnail_url",
    ):
        assert key in ui
