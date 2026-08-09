# Meal Planning

[![CI](https://github.com/shawnwollenberg/meal-planning/actions/workflows/ci.yml/badge.svg)](https://github.com/shawnwollenberg/meal-planning/actions/workflows/ci.yml)

Personal/family meal-planning web app: recipes → weekly dinners → grocery list → Kroger product match → cart handoff.

**Current milestone: Phase 1 — usable local-first vertical slice.**

Recipes, weekly meal plans, deterministic grocery lists, home checks, product
preferences, and reviewed Kroger cart handoff run locally. Cognito and AWS remain deferred.

## Why Phase 0 first

The core value depends on the Kroger Public API. We prove OAuth, location search, product search, and explicit cart add **before** investing in the full product surface.

## Repository layout

```
docs/                     Living architecture & Kroger findings
backend/
  src/meal_planning/
    kroger/               Kroger adapter (unit-testable)
    spike/                Local FastAPI + minimal UI
  tests/                  Mocked integration tests
.env.example              Credential template (no secrets)
```

## What works now

- Create and edit structured recipes
- Schedule and edit Monday–Sunday dinners with serving adjustments
- Aggregate matching ingredient names and units deterministically
- Mark groceries already at home or skipped
- Search Kroger products at a selected store and remember confirmed UPC choices
- Choose explicit Kroger package counts for every matched grocery item
- Review cart readiness and explicitly add confirmed products
- Persist local application data in `backend/.data/meal_planning.sqlite3`
- Download a portable JSON data backup from the Kroger tab

## Quick start

### 1. Configure secrets

```bash
cp .env.example .env
```

Set `KROGER_CLIENT_ID` and `KROGER_CLIENT_SECRET` from the [Kroger Developer Portal](https://developer.kroger.com/manage/apps).
Register redirect URI: `http://localhost:8765/oauth/callback`.

### 2. Install & test

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
ruff check src tests
```

### 3. Run the local spike

```bash
python -m meal_planning.spike.app
```

Open [http://127.0.0.1:8765/](http://127.0.0.1:8765/). Follow
[docs/phase-1-testing.md](docs/phase-1-testing.md) for the complete workflow and
[docs/phase-0-testing.md](docs/phase-0-testing.md) for live Kroger acceptance.

## Documentation

| Doc | Contents |
| --- | --- |
| [docs/architecture.md](docs/architecture.md) | Stack, layout, security |
| [docs/domain-model.md](docs/domain-model.md) | Household, recipes, cart runs, … |
| [docs/kroger-integration.md](docs/kroger-integration.md) | API contract findings & limits |
| [docs/decision-log.md](docs/decision-log.md) | Architectural decisions |
| [docs/phase-0-testing.md](docs/phase-0-testing.md) | Manual acceptance checklist |
| [docs/phase-1-testing.md](docs/phase-1-testing.md) | End-to-end local workflow checklist |

## Critical Kroger limitation (read this)

The **public Cart API can add items** (`PUT /v1/cart/add`) but **cannot read or edit cart contents**.
Verification after add is HTTP success + checking the real Kroger cart UI.
We use a **local idempotency ledger** so retries do not uncontrolled-duplicate adds.

## Next

Complete real-account Kroger OAuth/cart acceptance, then use the local app for a few
real weekly plans before deciding whether cloud deployment or recipe import is worthwhile.

## Security

- Never commit `.env` or token files under `backend/.data/`
- Logs redact bearer tokens and secrets
- Cart mutations are explicit and auditable locally
