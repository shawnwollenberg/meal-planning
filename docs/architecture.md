# Architecture

Living document. Updated as milestones land.

## Product goal (reminder)

Turn a week’s selected meals into an accurate Kroger cart with as little manual work as possible — for a single household, not multi-tenant SaaS.

## Delivery strategy

1. **Phase 0 (built; live acceptance pending)** — Kroger API feasibility spike.
2. **Phase 1 (current)** — Local-first vertical slice: recipes → meal plan → grocery list → home check → product match → cart add.
3. **Phase 2** — AWS deploy (SAM): Cognito, API Gateway HTTP API, Lambda, DynamoDB, S3 + CloudFront.
4. **Later** — AI assist, pantry inventory, recipe import, multi-user household roles.

## Target production stack (not built yet)

| Layer | Choice | Why |
| --- | --- | --- |
| Frontend | React + TS + Vite | Mobile-first SPA |
| Backend | Python Lambda + API Gateway HTTP API | Serverless, low cost |
| DB | DynamoDB | Managed, pay-per-use |
| Auth | Cognito | Managed user auth |
| Hosting | S3 + CloudFront + ACM | Cheap static hosting |
| Secrets | SSM Parameter Store SecureString | Sufficient for API keys |
| IaC | AWS SAM | Fits Lambda-centric apps |
| External | Kroger Public APIs | Cart/product/location |

**Constraints:** no VPC, NAT, ALB, K8s, or always-on compute.

## Phase 0 layout

```
meal-planning/
  .env.example
  docs/
  backend/
    src/meal_planning/
      config.py              # env settings
      logging_utils.py       # secret redaction
      kroger/                # adapter (testable without Lambda)
        client.py            # HTTP + OAuth
        service.py           # workflow facade
        models.py            # pydantic shapes
        token_store.py       # local token files
        idempotency.py       # cart-run ledger
      spike/
        app.py               # local FastAPI harness
        static/index.html    # tiny mobile-friendly UI
    tests/
```

Business logic lives under `meal_planning/kroger/` and is independent of the spike HTTP layer so the same code can later sit behind Lambda handlers.

## Phase 1 local architecture

`meal_planning/phase1.py` owns the local domain models, deterministic grocery-list
generation, and a small SQLite repository. The database is stored at
`backend/.data/meal_planning.sqlite3`. SQLite foreign keys protect recipe/plan
relationships and WAL mode supports the local FastAPI request model.

Schema changes use additive migrations tracked by SQLite `user_version`, so existing
local data is upgraded when the application starts. The UI also exposes a read-only
JSON export containing recipes, plans, grocery states, and product preferences.

Ingredient aggregation deliberately uses normalized ingredient name **and unit**. The
app does not silently convert units or infer that similar names are interchangeable.
Remembered Kroger products begin future lists in `needs_confirmation`, never auto-add.
Editing a plan regenerates calculated quantities. Safe household decisions such as
`already_have` and `skipped` survive when the same ingredient remains; matched products
are retained but return to `needs_confirmation`.

Editing a recipe applies the same regeneration rule to every saved plan using that
recipe. This prevents a plan from displaying grocery quantities calculated from an older
recipe version. Only one meal plan is allowed for a given week in the local workflow.
Plan entries can carry a dinner date, validated to fall between the selected week start
and the following six days. Older databases migrate with unscheduled entries intact.

Once any product in a plan is recorded as added to Kroger, the plan becomes a historical
snapshot: plan edits are rejected, recipe edits do not regenerate its grocery list, and
the UI labels it **Cart submitted**. This prevents a completed cart payload from becoming
eligible for a second submission through later recipe changes.

## Security principles

- Never log OAuth tokens, client secrets, Authorization headers, or code verifiers.
- Token diagnostics contain only booleans and metadata—never full values or prefixes.
- Redaction covers Bearer and Basic Authorization headers plus quoted JSON token fields.
- Tokens stored only under a gitignored data directory with restricted permissions where possible.
- Every cart mutation is explicit, recorded, and retry-safe via a local idempotency key.
- Plan cart keys are derived from the exact plan, modality, UPCs, and package counts. A
  repeated click therefore reuses the same key instead of silently creating a fresh retry.
- A previously failed cart key is not replayed automatically because a network error may
  occur after Kroger accepted the request. Manual Kroger-cart review is required first.
- `added_to_cart` and `cart_failed` are system-owned states. The public local API cannot
  forge them, and an added item is locked because the public Kroger API cannot remove it.
- Uncertain product matches must never auto-add (enforced in later phases; Phase 0 only adds what the user clicks).

## AI policy

- Phase 0/1: no LLM required.
- Later: LLM only for ambiguous NL tasks (parse recipe, suggest meals). Deterministic code owns quantities, money, and cart ops.
