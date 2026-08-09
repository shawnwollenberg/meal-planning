# Decision log

Short record of important choices. Newest first.

## 2026-08-09 — Token summaries contain no token prefix

**Decision:** Remove access-token prefixes from diagnostics and redact complete Basic/Bearer
Authorization values plus quoted JSON secret fields.

**Why:** Token fragments have no troubleshooting value here. Logging no portion of a token
is simpler to reason about and matches the project's stated security boundary.

## 2026-08-09 — Cart-submitted plans become snapshots

**Decision:** Freeze a plan after any item is recorded as added to Kroger. Recipe edits skip
regeneration for frozen plans, and direct plan edits are rejected.

**Why:** Regenerating a submitted list could turn already-added products back into
confirmable items and enable an accidental second cart submission.

## 2026-08-09 — Added cart items are immutable locally

**Decision:** Once an item is recorded as added to Kroger, hide local skip/edit actions and
reject manual status changes through the API. Cart result states are system-owned.

**Why:** Kroger's public API cannot remove items. Allowing a local “skip” afterward would
falsely imply the external cart had changed.

## 2026-08-09 — Weekly meals carry validated dinner dates

**Decision:** Store an optional date on every plan entry and validate it falls within the
plan's seven-day window.

**Why:** A collection of recipes is not quite a weekly dinner plan. Explicit dates make the
plan useful at a glance while leaving migrated, previously unscheduled entries valid.

## 2026-08-09 — Plan cart retries use deterministic keys

**Decision:** Derive plan-cart idempotency keys from plan ID, modality, UPCs, and package
counts. Refuse automatic replay of a key whose prior outcome was recorded as failed.

**Why:** Generating a new UUID for every click defeats duplicate protection after a timeout.
A failed client request can still have reached Kroger, so the user must inspect the real cart
before intentionally trying again.

## 2026-08-09 — Recipe edits propagate to saved plans

**Decision:** Editing a recipe transactionally regenerates every grocery list that uses
the recipe, using the same preservation and reconfirmation rules as a plan edit.

**Why:** A stored grocery list must not silently retain quantities from an obsolete recipe
version. Transactional regeneration keeps recipes, plans, and shopping state consistent.

## 2026-08-09 — Edited plans require product reconfirmation

**Decision:** Regenerating a grocery list preserves home/skip decisions and product
selections for unchanged ingredients, but a preserved product returns to
`needs_confirmation`.

**Why:** Meal or serving changes can alter how many packages are appropriate. Keeping the
selection saves work; requiring confirmation prevents a stale cart quantity.

## 2026-08-09 — Package counts are explicit

**Decision:** The user chooses a whole package count from 1–99 when confirming a product.

**Why:** Kroger package-size strings are not reliable enough for automatic unit conversion.
Explicit counts are safer than silently adding one package or guessing conversions.

## 2026-08-09 — Phase 1 uses local SQLite

**Decision:** Persist recipes, plans, shopping items, and product preferences in SQLite
under the existing local data directory.

**Why:** It provides transactions, constraints, and an easy local backup without adding
cloud infrastructure before the household workflow has been validated.

## 2026-08-09 — Conservative ingredient and product matching

**Decision:** Aggregate only identical normalized names with identical units. Remembered
UPCs require confirmation on every newly generated list.

**Why:** Quantity conversion and fuzzy ingredient equivalence can silently create bad
shopping lists. Deterministic behavior and explicit confirmation are safer defaults.

## 2026-08-07 — Phase 0: custom Kroger adapter, not third-party SDK

**Decision:** Implement our own thin Python adapter (`httpx` + pydantic) instead of depending on community `kroger-api` packages.

**Why:** Full control over logging/redaction, idempotency, models, and testability; avoid transitive surprises; keep dependency surface small for a personal app.

## 2026-08-07 — Phase 0: local FastAPI harness instead of full React/AWS

**Decision:** Ship a single local FastAPI app + one HTML page for interactive Kroger testing.

**Why:** Fastest path to prove OAuth + cart risk. Cognito/CloudFront/DynamoDB add no value until Kroger feasibility is proven.

## 2026-08-07 — Local cart idempotency ledger

**Decision:** Persist cart-run records keyed by client `idempotency_key`. Successful keys skip re-calls unless `force=true`.

**Why:** Public Cart API has no GET cart and no documented server idempotency key. Blind retries can duplicate line items.

## 2026-08-07 — PKCE on authorization code flow

**Decision:** Always use S256 PKCE for user OAuth in Phase 0.

**Why:** Industry best practice; protects auth codes on localhost redirects; supported by Kroger authorize/token endpoints.

## 2026-08-07 — SAM preferred later; not started now

**Decision:** Defer AWS SAM/CDK until after Phase 1 local vertical slice feels useful.

**Why:** User request: stop after Phase 0; avoid premature infrastructure cost and complexity.

## 2026-08-07 — Data dir resolved from package root, not cwd

**Decision:** Default `MEAL_PLANNING_DATA_DIR` to absolute `backend/.data` derived from `config.py` location; relative env values resolve from `backend/` (or repo root if prefixed with `backend/`).

**Why:** Running the spike from `backend/` with a default of `backend/.data` previously created `backend/backend/.data`.

## 2026-08-07 — OAuth state treated as a secret file

**Decision:** Persist PKCE `oauth_state.json` with `0600` permissions, atomic write, and a TTL (default 600s).

**Why:** Code verifier is sensitive; unbounded lifetime on disk expands interception risk.

## 2026-08-07 — Idempotency keys bound to item payload

**Decision:** Successful key reuse with identical items → `skipped_duplicate`; different items → `idempotency_conflict` (no Kroger call).

**Why:** Key-only matching was safe against extra adds but could mislead callers who reused a key for new UPCs.

## 2026-08-07 — Atomic JSON ledger writes

**Decision:** Token store, OAuth state, and cart ledger write via temp file + `os.replace`.

**Why:** Interrupted direct writes could corrupt the ledger and weaken duplicate protection.

## 2026-08-08 — Atomic cart reserve (lookup + pending under one lock)

**Decision:** `CartIdempotencyLedger.reserve(key, items)` performs existence checks and the pending write under a single lock. Concurrent same-key claims get `already_in_progress` instead of a second Kroger call.

**Why:** Separate `get` then `save(pending)` left a race window for double-clicks / overlapping requests despite the stated retry guarantee.

## Open decisions (later)

- DynamoDB single-table vs multi-table for household domain
- Where to store Kroger refresh tokens in production (SSM vs DynamoDB encrypted attribute)
- Whether partner-level Kroger APIs are ever needed (richer cart) vs public-only forever
