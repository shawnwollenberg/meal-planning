# Kroger integration findings

Research date: 2026-08-07. Based on [Kroger Developer Portal](https://developer.kroger.com/) public documentation and observed public API shapes used by community clients.

**Status:** Phase 0 adapter implemented against documented public endpoints. Real-account acceptance tests require your credentials and interactive OAuth — **not completed by the agent**.

## Environments

| Item | Value |
| --- | --- |
| API base | `https://api.kroger.com` |
| OAuth authorize | `GET /v1/connect/oauth2/authorize` |
| OAuth token | `POST /v1/connect/oauth2/token` |
| Locations | `GET /v1/locations` |
| Location by id | `GET /v1/locations/{locationId}` |
| Products search | `GET /v1/products` |
| Product by id | `GET /v1/products/{productId}` |
| Cart add | `PUT /v1/cart/add` |
| Identity profile | `GET /v1/identity/profile` (fallback: `/v1/connect/oauth2/profile`) |

There is no separate public sandbox for Authorization Code flows; testing uses production APIs with a personal Kroger account (per Kroger FAQ).

## OAuth

### Client credentials (service)

- Used for **Locations** and **Products** (public catalog data).
- Scope: `product.compact` (locations work with the same client token in practice).
- `POST /v1/connect/oauth2/token` with `grant_type=client_credentials` and HTTP Basic (`client_id:client_secret`).

### Authorization code (user)

- Required for **Cart** operations (and profile).
- Scopes used by Phase 0: `cart.basic:write profile.compact product.compact`
- PKCE (S256) is implemented and recommended.
- Redirect URI must exactly match the value registered on the Kroger app.
- Token response may include `refresh_token`; refresh uses `grant_type=refresh_token`.

### Security in our code

- Tokens written only under `MEAL_PLANNING_DATA_DIR` (gitignored).
- Logs use redaction filters; token summaries never include full secrets.
- OAuth `state` is checked on callback to mitigate CSRF.

## Locations API

Query params (public):

- `filter.zipCode.near`
- `filter.latLong.near` / `filter.lat.near` + `filter.lon.near`
- `filter.radiusInMiles` (1–100)
- `filter.limit` (1–200)
- `filter.chain`, `filter.department`, `filter.locationId`

Useful fields: `locationId`, `name`, `chain`, address lines, phone, hours, departments, geolocation.

## Products API

Query params:

- `filter.term` — search text
- `filter.locationId` — **required for store-specific price/availability**
- `filter.productId`, `filter.brand`, `filter.fulfillment`
- `filter.start`, `filter.limit`

Useful matching-UI fields we extract:

- `productId` / UPC
- `description`, `brand`, `categories`
- package `size`
- `price.regular` / `price.promo`
- thumbnail image URL
- aisle locations, temperature, fulfillment flags, inventory when present

**Note:** Cart add uses a UPC string. In public API responses, `productId` is typically the UPC used for cart operations.

## Cart API (public) — critical limitations

Public Cart API capability is essentially:

> **Add an item to an authenticated customer’s cart.**

Documented operation:

```http
PUT /v1/cart/add
Authorization: Bearer <user_access_token>
Content-Type: application/json

{
  "items": [
    { "upc": "0001111041700", "quantity": 1, "modality": "PICKUP" }
  ]
}
```

- `modality`: `PICKUP` or `DELIVERY`
- Success is typically **HTTP 204 No Content**
- **No public GET cart** to list current cart contents
- **No public remove/update** on the public cart product (partner APIs are broader but not available to standard public apps)
- Checkout, timeslots, payment, and substitution preferences remain on **kroger.com / Kroger app**

### Implications for our product

1. Verification after add is **limited to HTTP success + user confirmation in Kroger UI**.
2. We must implement **our own idempotency** (Phase 0 local ledger) so retries do not blindly re-add.
3. We cannot build a full “mirror of the Kroger cart” UI from public APIs alone.
4. Handoff to Kroger for final review is not optional — it is the designed end of the public API surface.

## Rate limits (public, approximate from community/docs)

| API | Approx limit |
| --- | --- |
| Products | ~10,000 calls/day |
| Locations | ~1,600 calls/day per endpoint |
| Cart | ~5,000 calls/day |
| Identity | ~5,000 calls/day |

Phase 0 surfaces HTTP 429 with `Retry-After` when present.

## Assumptions vs reality

| Assumption | Reality (public API) |
| --- | --- |
| We can read cart after add | **No** public GET cart |
| We can remove failed/wrong items via API | **Not** on public Cart API |
| Cart add is idempotent server-side | **Not guaranteed**; client must track attempts |
| Sandbox for OAuth user flows | **Production** testing with personal account |
| Product search without location | Works but **prices/availability need locationId** |
| LLM needed for cart | **No** — deterministic UPC + quantity only |

## Phase 0 adapter behavior

| Acceptance criterion | Implementation |
| --- | --- |
| Secure local credentials | `.env` / env vars; `.env.example` only in git |
| OAuth authorize + callback | Spike UI + `/oauth/callback` |
| Tokens not logged | Redacting logger + public summaries |
| Location search | `search_locations` |
| Product search at location | `search_products` + matching UI fields |
| Explicit cart add | `PUT /v1/cart/add` only on user click |
| Verify result | HTTP status + local cart-run record; documents GET gap |
| Rate limit diagnostics | `KrogerRateLimitError.diagnostic()` |
| Retry safety | `ledger.reserve()` atomic claim; same key+items skip; pending blocks overlap; different items → conflict |
| OAuth PKCE state | `oauth_state.json` mode `0600`, TTL (default 10m), atomic write |
| Runtime data dir | Resolved from package path (`backend/.data`), not process cwd |

## Unverified until you run real-account tests

- Exact token lifetime and refresh-token rotation policy for your app
- Whether your registered scopes are approved / enabled
- Cart add behavior with PICKUP vs DELIVERY for your store
- Edge cases: out-of-stock UPCs, age-restricted items, weighted produce
- Any additional headers or modality requirements Kroger may enforce
