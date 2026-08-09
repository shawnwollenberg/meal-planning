"""High-level Kroger operations used by the Phase 0 spike and future app code."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from meal_planning.config import Settings
from meal_planning.kroger.client import KrogerClient
from meal_planning.kroger.errors import KrogerAuthError, KrogerConfigError
from meal_planning.kroger.idempotency import CartIdempotencyLedger
from meal_planning.kroger.models import (
    CartAddResult,
    CartItemRequest,
    CartRunRecord,
    FulfillmentModality,
    Location,
    OAuthState,
    Product,
    TokenSet,
    UserProfile,
)
from meal_planning.kroger.token_store import TokenStore
from meal_planning.secure_io import write_text_atomic

logger = logging.getLogger(__name__)


class KrogerService:
    """Facade for OAuth + location + product + cart workflows."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: KrogerClient | None = None,
        ledger: CartIdempotencyLedger | None = None,
        oauth_state_path: Path | None = None,
    ) -> None:
        if not settings.credentials_configured():
            missing = ", ".join(settings.missing_credentials())
            raise KrogerConfigError(f"Missing credentials: {missing}")

        settings.ensure_data_dir()
        token_store = TokenStore(settings.data_dir)
        self.settings = settings
        self.client = client or KrogerClient(
            client_id=settings.kroger_client_id,
            client_secret=settings.kroger_client_secret,
            redirect_uri=settings.kroger_redirect_uri,
            base_url=settings.kroger_api_base_url,
            token_store=token_store,
        )
        self.ledger = ledger or CartIdempotencyLedger(
            settings.data_dir / "cart_idempotency.json"
        )
        self._oauth_state_path = oauth_state_path or (
            settings.data_dir / "oauth_state.json"
        )
        self._pending_oauth: OAuthState | None = None

    def close(self) -> None:
        self.client.close()

    # ---------------------------------------------------------------- Status

    def status(self) -> dict[str, Any]:
        user = self.client.load_user_token()
        return {
            "credentials_configured": self.settings.credentials_configured(),
            "redirect_uri": self.settings.kroger_redirect_uri,
            "api_base_url": self.settings.kroger_api_base_url,
            "default_zip": self.settings.kroger_default_zip,
            "user_authenticated": user is not None,
            "user_token": user.public_summary() if user else None,
            "scopes_client": self.settings.kroger_client_scope,
            "scopes_user": self.settings.kroger_user_scopes,
        }

    # ------------------------------------------------------------------ OAuth

    def begin_oauth(self, *, banner: str | None = None) -> dict[str, str]:
        state = self.client.generate_state()
        verifier, challenge = self.client.generate_pkce_pair()
        oauth_state = OAuthState(state=state, code_verifier=verifier)
        self._pending_oauth = oauth_state
        self._persist_oauth_state(oauth_state)
        url = self.client.build_authorization_url(
            scope=self.settings.kroger_user_scopes,
            state=state,
            code_challenge=challenge,
            banner=banner,
        )
        logger.info("OAuth authorization URL generated (state set, PKCE S256)")
        return {"authorization_url": url, "state": state}

    def complete_oauth(self, *, code: str, state: str) -> TokenSet:
        pending = self._load_oauth_state()
        if not pending:
            raise KrogerAuthError("No pending OAuth state; start login again")
        if pending.state != state:
            raise KrogerAuthError("OAuth state mismatch; possible CSRF — start again")
        token = self.client.exchange_authorization_code(
            code=code, code_verifier=pending.code_verifier
        )
        self._clear_oauth_state()
        logger.info("OAuth completed successfully")
        return token

    def logout(self) -> None:
        self.client.clear_user_token()
        logger.info("User token cleared")

    def get_profile(self) -> UserProfile:
        response = self.client.request("GET", "/v1/identity/profile", auth="user")
        # Some docs also reference /v1/connect/oauth2/profile
        payload = response.json()
        data = payload.get("data", payload)
        return UserProfile.model_validate(data)

    def get_profile_safe(self) -> dict[str, Any]:
        """Try identity profile; fall back to oauth2 profile endpoint."""
        try:
            response = self.client.request("GET", "/v1/identity/profile", auth="user")
            return {"endpoint": "/v1/identity/profile", "data": response.json()}
        except Exception as first:
            logger.info(
                "Identity profile failed (%s); trying oauth2 profile",
                type(first).__name__,
            )
            response = self.client.request(
                "GET", "/v1/connect/oauth2/profile", auth="user"
            )
            return {"endpoint": "/v1/connect/oauth2/profile", "data": response.json()}

    # -------------------------------------------------------------- Locations

    def search_locations(
        self,
        *,
        zip_code: str | None = None,
        radius_miles: int = 10,
        limit: int = 10,
        chain: str | None = None,
    ) -> list[Location]:
        zip_code = zip_code or self.settings.kroger_default_zip
        params: dict[str, Any] = {
            "filter.zipCode.near": zip_code,
            "filter.radiusInMiles": radius_miles,
            "filter.limit": limit,
        }
        if chain:
            params["filter.chain"] = chain
        response = self.client.request(
            "GET", "/v1/locations", auth="client", params=params
        )
        payload = response.json()
        locations = [
            Location.model_validate(item) for item in payload.get("data", [])
        ]
        logger.info(
            "Location search zip=%s returned %s result(s)", zip_code, len(locations)
        )
        return locations

    def get_location(self, location_id: str) -> Location:
        response = self.client.request(
            "GET", f"/v1/locations/{location_id}", auth="client"
        )
        payload = response.json()
        data = payload.get("data", payload)
        return Location.model_validate(data)

    # --------------------------------------------------------------- Products

    def search_products(
        self,
        *,
        term: str,
        location_id: str,
        limit: int = 10,
        start: int = 0,
        brand: str | None = None,
        fulfillment: str | None = None,
    ) -> list[Product]:
        params: dict[str, Any] = {
            "filter.term": term,
            "filter.locationId": location_id,
            "filter.limit": limit,
            "filter.start": start,
        }
        if brand:
            params["filter.brand"] = brand
        if fulfillment:
            params["filter.fulfillment"] = fulfillment
        response = self.client.request(
            "GET", "/v1/products", auth="client", params=params
        )
        payload = response.json()
        products = [Product.model_validate(item) for item in payload.get("data", [])]
        logger.info(
            "Product search term=%r location=%s returned %s result(s)",
            term,
            location_id,
            len(products),
        )
        return products

    def get_product(self, product_id: str, *, location_id: str | None = None) -> Product:
        params: dict[str, Any] = {}
        if location_id:
            params["filter.locationId"] = location_id
        response = self.client.request(
            "GET",
            f"/v1/products/{product_id}",
            auth="client",
            params=params or None,
        )
        payload = response.json()
        data = payload.get("data", payload)
        return Product.model_validate(data)

    # ------------------------------------------------------------------- Cart

    def add_to_cart(
        self,
        items: list[CartItemRequest],
        *,
        idempotency_key: str | None = None,
        force: bool = False,
    ) -> CartAddResult:
        """Add items to the authenticated user's Kroger cart.

        Public Cart API: PUT /v1/cart/add
        Success is typically HTTP 204 with empty body.
        There is no public GET cart endpoint to verify contents — verification
        is limited to HTTP success + local ledger recording.
        """
        if not items:
            raise ValueError("At least one cart item is required")

        # Do not consume an idempotency key merely because OAuth was not completed.
        if not self.client.user_authenticated():
            raise KrogerAuthError(
                "No user token available. Complete OAuth authorization first."
            )

        key = idempotency_key or str(uuid.uuid4())
        # Lookup + pending claim are one critical section (see ledger.reserve).
        reservation = self.ledger.reserve(
            idempotency_key=key, items=items, force=force
        )

        if reservation.name == "skipped_duplicate":
            existing = reservation.record
            logger.info(
                "Skipping cart add for idempotency_key=%s (already succeeded)", key
            )
            return CartAddResult(
                status="skipped_duplicate",
                idempotency_key=key,
                items=items,
                http_status=existing.http_status,
                message=(
                    "This idempotency key already completed successfully for the "
                    "same items. Kroger was not called again. Pass force=true only "
                    "if you intentionally want another add (may create duplicates)."
                ),
                verified=False,
                verification_note=(
                    "Public Cart API cannot read cart contents; prior success "
                    "was recorded locally only."
                ),
                raw_response=existing.kroger_response,
            )

        if reservation.name == "already_in_progress":
            existing = reservation.record
            logger.info(
                "Cart add already in progress for idempotency_key=%s", key
            )
            return CartAddResult(
                status="already_in_progress",
                idempotency_key=key,
                items=items,
                http_status=None,
                message=(
                    "A cart add with this idempotency key is already in progress "
                    "(for example a double-click or overlapping request). "
                    "Kroger was not called again. Wait for the first request, "
                    "or use force=true only if you intentionally want another add."
                ),
                verified=False,
                verification_note=(
                    "Concurrent protection is local: pending claim is held until "
                    "success or failure is recorded."
                ),
                raw_response=None,
                prior_items=existing.items,
            )

        if reservation.name == "previous_failure":
            existing = reservation.record
            logger.warning(
                "Refusing automatic replay after failed cart run key=%s", key
            )
            return CartAddResult(
                status="previous_failure",
                idempotency_key=key,
                items=items,
                http_status=existing.http_status,
                message=(
                    "A prior cart attempt with this exact key failed or had an "
                    "uncertain outcome. Kroger was not called again. Check the "
                    "Kroger cart before any intentional retry."
                ),
                verified=False,
                verification_note=(
                    "Automatic replay is blocked because a network failure can occur "
                    "after Kroger accepted an item."
                ),
                raw_response=existing.kroger_response,
                prior_items=existing.items,
            )

        if reservation.name == "idempotency_conflict":
            existing = reservation.record
            logger.warning(
                "Idempotency key=%s reused with different items; refusing",
                key,
            )
            return CartAddResult(
                status="idempotency_conflict",
                idempotency_key=key,
                items=items,
                http_status=existing.http_status,
                message=(
                    "This idempotency key is already bound to a different item set. "
                    "Kroger was not called. Use a new key for new items, or "
                    "force=true only if you intentionally want another add "
                    "(may create duplicates)."
                ),
                verified=False,
                verification_note=(
                    "Idempotency keys are bound to the original request payload."
                ),
                raw_response=existing.kroger_response,
                prior_items=existing.items,
            )

        pending = reservation.record
        cart_run_id = pending.cart_run_id
        body = {
            "items": [
                {
                    "upc": item.upc,
                    "quantity": item.quantity,
                    "modality": item.modality.value,
                }
                for item in items
            ]
        }

        try:
            response = self.client.request(
                "PUT",
                "/v1/cart/add",
                auth="user",
                json_body=body,
            )
            result = CartAddResult(
                status="success",
                idempotency_key=key,
                items=items,
                http_status=response.status_code,
                message=(
                    f"Kroger accepted cart add (HTTP {response.status_code}). "
                    "Confirm items in the Kroger app or website before checkout."
                ),
                verified=False,
                verification_note=(
                    "Kroger Public Cart API does not provide a GET cart endpoint. "
                    "HTTP 2xx (typically 204) is the only API-level confirmation. "
                    "Manual verification in Kroger UI is required for full confidence."
                ),
                raw_response=None
                if response.status_code == 204
                else self._try_json(response),
            )
            completed = CartRunRecord(
                cart_run_id=cart_run_id,
                idempotency_key=key,
                items=items,
                status="success",
                http_status=response.status_code,
                kroger_response=result.raw_response,
                message=result.message,
                completed_at=datetime.now(UTC),
            )
            self.ledger.save(completed)
            return result
        except Exception as exc:
            failed = CartRunRecord(
                cart_run_id=cart_run_id,
                idempotency_key=key,
                items=items,
                status="failed",
                message=str(exc),
                completed_at=datetime.now(UTC),
            )
            if hasattr(exc, "status_code"):
                failed.http_status = exc.status_code
                failed.kroger_response = getattr(exc, "response_body", None)
            self.ledger.save(failed)
            raise

    def list_cart_runs(self, limit: int = 20) -> list[CartRunRecord]:
        return self.ledger.list_recent(limit=limit)

    # ------------------------------------------------------------- OAuth state

    def _persist_oauth_state(self, state: OAuthState) -> None:
        # PKCE verifier is as sensitive as a short-lived secret — 0600 + atomic write.
        write_text_atomic(
            self._oauth_state_path,
            state.model_dump_json(indent=2),
            mode=0o600,
        )

    def _load_oauth_state(self) -> OAuthState | None:
        ttl = self.settings.oauth_state_ttl_seconds
        if self._pending_oauth:
            if self._pending_oauth.is_expired(ttl):
                logger.warning("In-memory OAuth state expired; start login again")
                self._clear_oauth_state()
                return None
            return self._pending_oauth
        if not self._oauth_state_path.exists():
            return None
        try:
            loaded = OAuthState.model_validate_json(
                self._oauth_state_path.read_text(encoding="utf-8")
            )
        except Exception:
            self._clear_oauth_state()
            return None
        if loaded.is_expired(ttl):
            logger.warning(
                "OAuth state expired (ttl=%ss); clearing PKCE verifier", ttl
            )
            self._clear_oauth_state()
            return None
        self._pending_oauth = loaded
        return loaded

    def _clear_oauth_state(self) -> None:
        self._pending_oauth = None
        if self._oauth_state_path.exists():
            self._oauth_state_path.unlink()

    @staticmethod
    def _try_json(response: Any) -> Any:
        try:
            return response.json()
        except Exception:
            return None


def cart_item(
    upc: str,
    quantity: int = 1,
    modality: FulfillmentModality | str = FulfillmentModality.PICKUP,
) -> CartItemRequest:
    if isinstance(modality, str):
        modality = FulfillmentModality(modality.upper())
    return CartItemRequest(upc=upc, quantity=quantity, modality=modality)
