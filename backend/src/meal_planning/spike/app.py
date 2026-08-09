"""Phase 0 local development server for Kroger feasibility testing.

Run:
  cd backend && python -m meal_planning.spike.app

Then open http://127.0.0.1:8765/
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from meal_planning.config import Settings, get_settings
from meal_planning.kroger.errors import (
    KrogerAPIError,
    KrogerAuthError,
    KrogerConfigError,
    KrogerRateLimitError,
)
from meal_planning.kroger.models import CartItemRequest
from meal_planning.kroger.service import KrogerService
from meal_planning.logging_utils import configure_logging
from meal_planning.phase1 import (
    CartPrepareInput,
    ItemStatusInput,
    MealPlanInput,
    Phase1Store,
    ProductMatchInput,
    RecipeInput,
)

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"


def plan_cart_key(plan_id: str, items: list[dict[str, Any]], modality: str) -> str:
    """Stable key for one exact plan cart payload, preventing fresh-key retries."""
    payload = {
        "plan_id": plan_id,
        "modality": modality,
        "items": sorted(
            [{"upc": item["upc"], "quantity": item["quantity"]} for item in items],
            key=lambda item: (item["upc"], item["quantity"]),
        ),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return f"plan-{uuid.uuid5(uuid.NAMESPACE_URL, canonical)}"


class CartAddBody(BaseModel):
    items: list[CartItemRequest] = Field(min_length=1)
    idempotency_key: str | None = None
    force: bool = False


def create_app(settings: Settings | None = None) -> FastAPI:
    configure_logging()
    settings = settings or get_settings()
    settings.ensure_data_dir()

    app = FastAPI(
        title="Meal Planning — Local Phase 1",
        version="0.1.0",
        description="Local meal planning with a Kroger Public API handoff.",
    )
    app.state.settings = settings
    app.state.service = None  # lazy
    app.state.phase1 = Phase1Store(settings.data_dir / "meal_planning.sqlite3")

    def phase1() -> Phase1Store:
        store = app.state.phase1
        assert isinstance(store, Phase1Store)
        return store

    def get_service() -> KrogerService:
        svc = app.state.service
        if svc is None:
            try:
                svc = KrogerService(settings)
                app.state.service = svc
            except KrogerConfigError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
        assert isinstance(svc, KrogerService)
        return svc

    @app.exception_handler(KrogerAuthError)
    async def _auth_err(_: Request, exc: KrogerAuthError) -> JSONResponse:
        return JSONResponse(status_code=401, content={"detail": str(exc)})

    @app.exception_handler(KrogerRateLimitError)
    async def _rate_err(_: Request, exc: KrogerRateLimitError) -> JSONResponse:
        return JSONResponse(
            status_code=429,
            content={"detail": str(exc), "diagnostics": exc.diagnostic()},
            headers={"Retry-After": exc.retry_after or "60"},
        )

    @app.exception_handler(KrogerAPIError)
    async def _api_err(_: Request, exc: KrogerAPIError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code or 502,
            content={"detail": str(exc), "diagnostics": exc.diagnostic()},
        )

    @app.exception_handler(KrogerConfigError)
    async def _cfg_err(_: Request, exc: KrogerConfigError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    # ---------------------------------------------------------------- Static

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    # ---------------------------------------------------------------- Status

    @app.get("/api/status")
    def status() -> dict[str, Any]:
        base = {
            "phase": 1,
            "credentials_configured": settings.credentials_configured(),
            "missing_credentials": settings.missing_credentials(),
            "redirect_uri": settings.kroger_redirect_uri,
            "api_base_url": settings.kroger_api_base_url,
            "default_zip": settings.kroger_default_zip,
            "user_authenticated": False,
            "user_token": None,
            "scopes_client": settings.kroger_client_scope,
            "scopes_user": settings.kroger_user_scopes,
            "notes": [
                "Public Cart API supports add only (PUT /v1/cart/add); no GET cart.",
                "Client credentials for locations/products; user OAuth for cart.",
                "Local idempotency ledger prevents uncontrolled retry duplicates.",
            ],
        }
        if not settings.credentials_configured():
            return base
        try:
            svc = get_service()
            base.update(svc.status())
        except Exception as exc:
            base["error"] = str(exc)
        return base

    # ----------------------------------------------------------------- OAuth

    @app.post("/api/oauth/start")
    def oauth_start() -> dict[str, str]:
        return get_service().begin_oauth()

    @app.get("/oauth/callback")
    def oauth_callback(
        code: str | None = None,
        state: str | None = None,
        error: str | None = None,
        error_description: str | None = None,
    ) -> RedirectResponse:
        if error:
            detail = quote(error_description or error)
            return RedirectResponse(url=f"/?oauth=error&detail={detail}")
        if not code or not state:
            return RedirectResponse(
                url="/?oauth=error&detail=missing_code_or_state"
            )
        try:
            get_service().complete_oauth(code=code, state=state)
        except Exception as exc:
            logger.exception("OAuth callback failed")
            return RedirectResponse(
                url=f"/?oauth=error&detail={quote(str(exc))}"
            )
        return RedirectResponse(url="/?oauth=success")

    @app.post("/api/oauth/logout")
    def oauth_logout() -> dict[str, str]:
        if settings.credentials_configured():
            get_service().logout()
        return {"status": "ok"}

    @app.get("/api/profile")
    def profile() -> dict[str, Any]:
        return get_service().get_profile_safe()

    # ------------------------------------------------------------- Locations

    @app.get("/api/locations")
    def locations(
        zip_code: str | None = None,
        radius_miles: int = Query(default=10, ge=1, le=100),
        limit: int = Query(default=10, ge=1, le=50),
    ) -> dict[str, Any]:
        locs = get_service().search_locations(
            zip_code=zip_code, radius_miles=radius_miles, limit=limit
        )
        return {
            "count": len(locs),
            "locations": [
                {
                    "location_id": loc.location_id,
                    "name": loc.name,
                    "chain": loc.chain,
                    "phone": loc.phone,
                    "display_address": loc.display_address(),
                    "address": loc.address.model_dump(by_alias=True)
                    if loc.address
                    else None,
                }
                for loc in locs
            ],
        }

    # -------------------------------------------------------------- Products

    @app.get("/api/products")
    def products(
        term: str = Query(min_length=1),
        location_id: str = Query(min_length=1),
        limit: int = Query(default=10, ge=1, le=50),
    ) -> dict[str, Any]:
        found = get_service().search_products(
            term=term, location_id=location_id, limit=limit
        )
        return {
            "count": len(found),
            "products": [p.matching_ui_fields() for p in found],
            "fields_note": (
                "These fields are intended to drive the eventual matching UI: "
                "description, brand, size, prices, UPC, thumbnail, aisle, temperature."
            ),
        }

    # ------------------------------------------------------------------ Cart

    @app.post("/api/cart/add")
    def cart_add(payload: CartAddBody) -> dict[str, Any]:
        result = get_service().add_to_cart(
            payload.items,
            idempotency_key=payload.idempotency_key,
            force=payload.force,
        )
        return result.model_dump(mode="json")

    @app.get("/api/cart/runs")
    def cart_runs(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
        runs = get_service().list_cart_runs(limit=limit)
        return {
            "count": len(runs),
            "runs": [r.model_dump(mode="json") for r in runs],
            "note": (
                "Local ledger only. Kroger Public API does not expose cart contents."
            ),
        }

    # Quick helper for docs/tests
    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "phase": "1"}

    # ------------------------------------------------------------ Phase 1

    @app.get("/api/recipes")
    def recipes() -> dict[str, Any]:
        values = phase1().list_recipes()
        return {"count": len(values), "recipes": values}

    @app.post("/api/recipes", status_code=201)
    def create_recipe(payload: RecipeInput) -> dict[str, Any]:
        return phase1().save_recipe(payload)

    @app.put("/api/recipes/{recipe_id}")
    def update_recipe(recipe_id: str, payload: RecipeInput) -> dict[str, Any]:
        try:
            return phase1().save_recipe(payload, recipe_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Recipe not found") from exc

    @app.delete("/api/recipes/{recipe_id}")
    def delete_recipe(recipe_id: str) -> dict[str, bool]:
        try:
            deleted = phase1().delete_recipe(recipe_id)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if not deleted:
            raise HTTPException(status_code=404, detail="Recipe not found")
        return {"deleted": True}

    @app.get("/api/meal-plans")
    def meal_plans() -> dict[str, Any]:
        values = phase1().list_plans()
        return {"count": len(values), "meal_plans": values}

    @app.post("/api/meal-plans", status_code=201)
    def create_meal_plan(payload: MealPlanInput) -> dict[str, Any]:
        try:
            return phase1().create_plan(payload)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.put("/api/meal-plans/{plan_id}")
    def update_meal_plan(plan_id: str, payload: MealPlanInput) -> dict[str, Any]:
        try:
            return phase1().update_plan(plan_id, payload)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Meal plan not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.delete("/api/meal-plans/{plan_id}")
    def delete_meal_plan(plan_id: str) -> dict[str, bool]:
        if not phase1().delete_plan(plan_id):
            raise HTTPException(status_code=404, detail="Meal plan not found")
        return {"deleted": True}

    @app.get("/api/meal-plans/{plan_id}/shopping-list")
    def shopping_list(plan_id: str) -> dict[str, Any]:
        if not phase1().get_plan(plan_id):
            raise HTTPException(status_code=404, detail="Meal plan not found")
        items = phase1().shopping_list(plan_id)
        return {"count": len(items), "items": items}

    @app.patch("/api/shopping-items/{item_id}/status")
    def shopping_item_status(item_id: str, payload: ItemStatusInput) -> dict[str, Any]:
        try:
            return phase1().set_item_status(item_id, payload.status)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Shopping item not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.put("/api/shopping-items/{item_id}/product")
    def shopping_item_product(item_id: str, payload: ProductMatchInput) -> dict[str, Any]:
        try:
            return phase1().match_product(item_id, payload)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Shopping item not found") from exc

    @app.post("/api/meal-plans/{plan_id}/cart/prepare")
    def prepare_cart(plan_id: str, payload: CartPrepareInput) -> dict[str, Any]:
        if not phase1().get_plan(plan_id):
            raise HTTPException(status_code=404, detail="Meal plan not found")
        items, blockers = phase1().cart_items(plan_id, payload.modality)
        return {
            "ready": bool(items) and not blockers,
            "items": items,
            "blockers": blockers,
            "idempotency_key": plan_cart_key(plan_id, items, payload.modality),
            "note": "Quantities are package counts and require confirmation before cart add.",
        }

    @app.post("/api/meal-plans/{plan_id}/cart/add")
    def add_plan_to_cart(
        plan_id: str,
        payload: CartPrepareInput,
        idempotency_key: str | None = Query(default=None, min_length=1),
    ) -> dict[str, Any]:
        prepared, blockers = phase1().cart_items(plan_id, payload.modality)
        if blockers:
            raise HTTPException(
                status_code=409,
                detail={"message": "Resolve every shopping item first", "blockers": blockers},
            )
        if not prepared:
            raise HTTPException(status_code=409, detail="No confirmed products to add")
        key = idempotency_key or plan_cart_key(plan_id, prepared, payload.modality)
        cart_items = [
            CartItemRequest(upc=item["upc"], quantity=item["quantity"], modality=item["modality"])
            for item in prepared
        ]
        try:
            result = get_service().add_to_cart(cart_items, idempotency_key=key)
        except KrogerAuthError:
            raise
        except Exception:
            phase1().mark_cart_result([item["shopping_item_id"] for item in prepared], False)
            raise
        succeeded = result.status in {"success", "skipped_duplicate"}
        if succeeded:
            phase1().mark_cart_result([item["shopping_item_id"] for item in prepared], True)
        return result.model_dump(mode="json")

    @app.get("/api/export")
    def export_data() -> JSONResponse:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return JSONResponse(
            content=phase1().export_data(),
            headers={
                "Content-Disposition": (
                    f'attachment; filename="meal-planning-backup-{stamp}.json"'
                )
            },
        )

    return app


app = create_app()


def main() -> None:
    settings = get_settings()
    configure_logging()
    logger.info(
        "Starting local meal planner on http://%s:%s",
        settings.spike_host,
        settings.spike_port,
    )
    if not settings.credentials_configured():
        logger.warning(
            "Credentials not configured. Copy .env.example to .env and set "
            "KROGER_CLIENT_ID / KROGER_CLIENT_SECRET."
        )
    uvicorn.run(
        "meal_planning.spike.app:app",
        host=settings.spike_host,
        port=settings.spike_port,
        reload=False,
    )


if __name__ == "__main__":
    main()
