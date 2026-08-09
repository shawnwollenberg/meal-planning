"""Pydantic models for Kroger API request/response shapes we care about."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class FulfillmentModality(StrEnum):
    PICKUP = "PICKUP"
    DELIVERY = "DELIVERY"


class TokenSet(BaseModel):
    """OAuth token payload. Secrets live only in memory/disk token store — never logs."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int | None = None
    refresh_token: str | None = None
    scope: str | None = None
    obtained_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def is_expired(self, skew_seconds: int = 60) -> bool:
        if self.expires_in is None:
            return False
        age = (datetime.now(UTC) - self.obtained_at).total_seconds()
        return age >= max(0, self.expires_in - skew_seconds)

    def public_summary(self) -> dict[str, Any]:
        return {
            "token_type": self.token_type,
            "expires_in": self.expires_in,
            "scope": self.scope,
            "has_refresh_token": bool(self.refresh_token),
            "obtained_at": self.obtained_at.isoformat(),
            "is_expired": self.is_expired(),
        }


class OAuthState(BaseModel):
    """CSRF state + PKCE verifier for authorization-code flow."""

    state: str
    code_verifier: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def is_expired(self, ttl_seconds: int = 600) -> bool:
        age = (datetime.now(UTC) - self.created_at).total_seconds()
        return age >= max(0, ttl_seconds)


class Address(BaseModel):
    address_line1: str | None = Field(default=None, alias="addressLine1")
    address_line2: str | None = Field(default=None, alias="addressLine2")
    city: str | None = None
    state: str | None = None
    zip_code: str | None = Field(default=None, alias="zipCode")
    county: str | None = None

    model_config = {"populate_by_name": True, "extra": "ignore"}


class Location(BaseModel):
    location_id: str = Field(alias="locationId")
    name: str | None = None
    chain: str | None = None
    address: Address | None = None
    phone: str | None = None
    geolocation: dict[str, Any] | None = None
    hours: dict[str, Any] | None = None
    departments: list[dict[str, Any]] | None = None

    model_config = {"populate_by_name": True, "extra": "ignore"}

    def display_address(self) -> str:
        if not self.address:
            return ""
        parts = [
            self.address.address_line1,
            self.address.city,
            self.address.state,
            self.address.zip_code,
        ]
        return ", ".join(p for p in parts if p)


class ProductPrice(BaseModel):
    regular: float | None = None
    promo: float | None = None
    regular_per_unit_estimate: float | None = Field(
        default=None, alias="regularPerUnitEstimate"
    )
    promo_per_unit_estimate: float | None = Field(
        default=None, alias="promoPerUnitEstimate"
    )

    model_config = {"populate_by_name": True, "extra": "ignore"}


class ProductItem(BaseModel):
    item_id: str | None = Field(default=None, alias="itemId")
    favorite: bool | None = None
    fulfillment: dict[str, Any] | None = None
    price: ProductPrice | None = None
    size: str | None = None
    sold_by: str | None = Field(default=None, alias="soldBy")
    inventory: dict[str, Any] | None = None
    national_price: ProductPrice | None = Field(default=None, alias="nationalPrice")

    model_config = {"populate_by_name": True, "extra": "ignore"}


class Product(BaseModel):
    product_id: str = Field(alias="productId")
    upc: str | None = None
    description: str | None = None
    brand: str | None = None
    categories: list[str] | None = None
    images: list[dict[str, Any]] | None = None
    items: list[ProductItem] = Field(default_factory=list)
    item_information: dict[str, Any] | None = Field(
        default=None, alias="itemInformation"
    )
    temperature: dict[str, Any] | None = None
    aisle_locations: list[dict[str, Any]] | None = Field(
        default=None, alias="aisleLocations"
    )

    model_config = {"populate_by_name": True, "extra": "ignore"}

    def primary_upc(self) -> str:
        """UPC used for cart operations. Public API expects UPC; productId is used in practice."""
        return self.upc or self.product_id

    def primary_size(self) -> str | None:
        if self.items:
            return self.items[0].size
        return None

    def primary_price(self) -> ProductPrice | None:
        if self.items and self.items[0].price:
            return self.items[0].price
        return None

    def thumbnail_url(self) -> str | None:
        if not self.images:
            return None
        for image in self.images:
            sizes = image.get("sizes") or []
            for size in sizes:
                url = size.get("url")
                if size.get("size") in {"thumbnail", "small", "medium"} and isinstance(
                    url, str
                ):
                    return url
            if sizes:
                first_url = sizes[0].get("url")
                if isinstance(first_url, str):
                    return first_url
        return None

    def matching_ui_fields(self) -> dict[str, Any]:
        """Fields useful for eventual product-matching UI."""
        price = self.primary_price()
        return {
            "product_id": self.product_id,
            "upc": self.primary_upc(),
            "description": self.description,
            "brand": self.brand,
            "size": self.primary_size(),
            "categories": self.categories,
            "price_regular": price.regular if price else None,
            "price_promo": price.promo if price else None,
            "thumbnail_url": self.thumbnail_url(),
            "aisle_locations": self.aisle_locations,
            "temperature": self.temperature,
            "item_information": self.item_information,
            "items_count": len(self.items),
            "fulfillment": self.items[0].fulfillment if self.items else None,
            "inventory": self.items[0].inventory if self.items else None,
        }


class CartItemRequest(BaseModel):
    upc: str
    quantity: int = Field(ge=1, le=99)
    modality: FulfillmentModality = FulfillmentModality.PICKUP


class CartAddResult(BaseModel):
    """Result of a cart mutation attempt (our record, not Kroger cart contents)."""

    # success | skipped_duplicate | already_in_progress | previous_failure |
    # idempotency_conflict | failed
    status: str
    idempotency_key: str
    items: list[CartItemRequest]
    http_status: int | None = None
    message: str
    verified: bool = False
    verification_note: str | None = None
    raw_response: Any = None
    prior_items: list[CartItemRequest] | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class UserProfile(BaseModel):
    id: str | None = None

    model_config = {"extra": "ignore"}


class CartRunRecord(BaseModel):
    """Phase 0 local stand-in for the eventual Cart Run domain object."""

    cart_run_id: str
    idempotency_key: str
    items: list[CartItemRequest]
    status: str
    http_status: int | None = None
    kroger_response: Any = None
    message: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
