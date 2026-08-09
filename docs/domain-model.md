# Domain model

Concepts are kept separate deliberately. Recipe ingredients ≠ Kroger products.

## Household

Shared family configuration.

- `household_id`, `name`
- preferred Kroger `location_id`
- default servings
- meal preferences (later)

## Recipe

- `recipe_id`, `household_id`, `title`, `servings`
- `ingredients[]`, `instructions`, `tags`
- optional `source_url`
- timestamps

## Recipe Ingredient

Preserve raw meaning and structure:

- `raw_text` — e.g. `"2 cups shredded sharp cheddar cheese"`
- `normalized_name` — e.g. `"shredded sharp cheddar cheese"`
- `quantity`, `unit`, `preparation`
- `optional`, `notes`

## Ingredient Concept

Household-normalized grocery concepts (yellow onion vs white onion stay distinct when they matter). Used for aggregation and preference lookup.

## Meal Plan

- `meal_plan_id`, `household_id`
- week/start date
- selected meals + planned servings
- status

## Shopping List

Generated from a meal plan version. Item lifecycle examples:

- `needs_home_check`
- `already_have`
- `needs_product_match`
- `matched`
- `needs_confirmation`
- `confirmed`
- `skipped`
- `added_to_cart`
- `cart_failed`

## Kroger Product Preference

Learned mapping from ingredient concept → preferred UPC(s), brand, package size, substitution rules, last confirmed date.

## Cart Run

Every attempt to mutate Kroger:

- `cart_run_id`, `household_id`, `meal_plan_id`, shopping list version
- requested items, confirmed UPCs
- per-item status, Kroger responses
- timestamps, idempotency key

**Phase 0** implements a local `CartRunRecord` + JSON ledger only.

## Pantry / Check at Home

Staples are not auto-deleted. User confirms availability under **Check at Home** (olive oil, salt, butter, flour, garlic, rice, …). Full inventory is later work.
