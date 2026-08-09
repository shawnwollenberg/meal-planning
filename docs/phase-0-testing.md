# Phase 0 acceptance testing guide

You perform the real-account steps. Automated tests cover mocked Kroger responses only.

## Prerequisites

1. Python 3.11+
2. Kroger developer account and registered application
3. A personal Kroger.com login you can authorize

## Kroger developer portal setup

1. Go to [https://developer.kroger.com/](https://developer.kroger.com/) and sign in / register.
2. Create an application: [Manage Apps → Register](https://developer.kroger.com/manage/apps/register).
3. Note **Client ID** and **Client Secret**.
4. Set **Redirect URI** exactly to:
   ```
   http://localhost:8765/oauth/callback
   ```
   (Must match `KROGER_REDIRECT_URI` in `.env`.)
5. Ensure the app can use public APIs and scopes:
   - `product.compact`
   - `cart.basic:write`
   - `profile.compact`
6. If the portal requires API product subscription for Cart / Products / Locations, enable them for your app.

## Local setup

```bash
cd /path/to/meal-planning
cp .env.example .env
# Edit .env — set KROGER_CLIENT_ID, KROGER_CLIENT_SECRET, optional KROGER_DEFAULT_ZIP

cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Automated checks (no Kroger account)

```bash
cd backend
source .venv/bin/activate
pytest -q
ruff check src tests
```

## Run the spike

```bash
cd backend
source .venv/bin/activate
python -m meal_planning.spike.app
```

Open: [http://127.0.0.1:8765/](http://127.0.0.1:8765/)

## Manual browser test script

### 1. Status

- [ ] Page loads; status shows **Credentials OK** if `.env` is set.
- [ ] **User not connected** before OAuth.

### 2. OAuth

- [ ] Click **Connect Kroger account**.
- [ ] Kroger login / consent appears.
- [ ] After approve, redirect lands on spike with `oauth=success`.
- [ ] Status shows **User connected**.
- [ ] Click **Fetch profile** — profile JSON appears (no access tokens printed).

### 3. Locations

- [ ] Enter your ZIP → **Search locations**.
- [ ] Stores list with names, addresses, `locationId`.
- [ ] Select your preferred store (Location ID fills).

### 4. Products

- [ ] Search e.g. `shredded cheddar`.
- [ ] Results show description, brand, size, price, UPC, image when available.
- [ ] Select a product (UPC fills).

### 5. Cart add

- [ ] Confirm modality (PICKUP recommended for first test).
- [ ] Note the **idempotency key**.
- [ ] Click **Add selected product to my Kroger cart**.
- [ ] Response status is `success` (HTTP 204 typical).
- [ ] Open [Kroger cart](https://www.kroger.com/cart) and confirm the item appears.
- [ ] Click add again **with the same idempotency key and same product** → status `skipped_duplicate`, item quantity should **not** increase solely from the spike.
- [ ] (Optional) Change UPC but keep the same key → status `idempotency_conflict` (no second Kroger call).
- [ ] Optionally generate a **new** key and add again → Kroger may show higher quantity (expected; proves non-idempotent API without our key).

### 6. Errors

- [ ] Invalid UPC (if easy to force) surfaces error diagnostics in the UI.
- [ ] Disconnect network or use bad secret temporarily → useful error, no secret leaked in page logs.

## Expected results summary

| Step | Expected |
| --- | --- |
| OAuth | Local callback succeeds; user token file under `backend/.data/` |
| Locations | ≥1 store near ZIP |
| Products | Structured fields sufficient for matching UI |
| Cart | HTTP 2xx/204; item visible on kroger.com |
| Retry same key | No second Kroger call |
| Logs | No full tokens / Authorization headers |

## Report back

Please share:

1. Pass/fail for each checkbox area
2. Any Kroger error payloads (redact tokens)
3. Whether cart items appeared as expected
4. Anything surprising about scopes, redirects, or modality
