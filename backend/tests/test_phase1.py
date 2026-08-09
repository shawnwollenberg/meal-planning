"""Phase 1 recipe, planning, shopping-list, and preference behavior."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest

from meal_planning.phase1 import (
    IngredientInput,
    MealPlanInput,
    Phase1Store,
    PlanEntryInput,
    ProductMatchInput,
    RecipeInput,
)


@pytest.fixture
def store(tmp_path: Path) -> Phase1Store:
    return Phase1Store(tmp_path / "meal-planning.sqlite3")


def recipe(title: str = "Tacos") -> RecipeInput:
    return RecipeInput(
        title=title,
        servings=4,
        ingredients=[
            IngredientInput(name="Yellow Onion", quantity=1, unit="item", check_at_home=True),
            IngredientInput(name="Black Beans", quantity=2, unit="can"),
        ],
        instructions="Cook and assemble.",
    )


def test_recipe_crud(store: Phase1Store) -> None:
    created = store.save_recipe(recipe())
    assert created["title"] == "Tacos"
    assert created["ingredients"][0]["check_at_home"] is True

    changed = recipe("Weeknight Tacos")
    changed.servings = 6
    updated = store.save_recipe(changed, created["id"])
    assert updated["servings"] == 6
    assert len(store.list_recipes()) == 1
    assert store.delete_recipe(created["id"]) is True
    assert store.list_recipes() == []


def test_plan_scales_and_aggregates_ingredients(store: Phase1Store) -> None:
    tacos = store.save_recipe(recipe())
    soup = store.save_recipe(
        RecipeInput(
            title="Bean Soup",
            servings=2,
            ingredients=[
                IngredientInput(name=" black   beans ", quantity=1, unit="can"),
                IngredientInput(name="Yellow Onion", quantity=0.5, unit="item"),
            ],
        )
    )
    plan = store.create_plan(
        MealPlanInput(
            week_start=date(2026, 8, 10),
            entries=[
                PlanEntryInput(recipe_id=tacos["id"], planned_servings=8),
                PlanEntryInput(recipe_id=soup["id"], planned_servings=4),
            ],
        )
    )
    items = store.shopping_list(plan["id"])
    beans = next(item for item in items if item["normalized_name"] == "black beans")
    onion = next(item for item in items if item["normalized_name"] == "yellow onion")
    assert beans["quantity"] == 6
    assert onion["quantity"] == 3
    assert onion["status"] == "needs_home_check"
    assert beans["status"] == "needs_product_match"


def test_product_preference_is_remembered_but_requires_confirmation(
    store: Phase1Store,
) -> None:
    first_recipe = store.save_recipe(recipe())
    first_plan = store.create_plan(
        MealPlanInput(
            week_start=date(2026, 8, 10),
            entries=[PlanEntryInput(recipe_id=first_recipe["id"], planned_servings=4)],
        )
    )
    beans = next(
        item for item in store.shopping_list(first_plan["id"])
        if item["normalized_name"] == "black beans"
    )
    store.match_product(
        beans["id"],
        ProductMatchInput(
            upc="0001111000001", description="Kroger Black Beans", size="15 oz"
        ),
    )
    assert store.shopping_list(first_plan["id"])[0]

    second_plan = store.create_plan(
        MealPlanInput(
            week_start=date(2026, 8, 17),
            entries=[PlanEntryInput(recipe_id=first_recipe["id"], planned_servings=4)],
        )
    )
    remembered = next(
        item for item in store.shopping_list(second_plan["id"])
        if item["normalized_name"] == "black beans"
    )
    assert remembered["matched_upc"] == "0001111000001"
    assert remembered["status"] == "needs_confirmation"


def test_cart_preparation_requires_resolved_items(store: Phase1Store) -> None:
    created = store.save_recipe(recipe())
    plan = store.create_plan(
        MealPlanInput(
            week_start=date(2026, 8, 10),
            entries=[PlanEntryInput(recipe_id=created["id"], planned_servings=4)],
        )
    )
    items = store.shopping_list(plan["id"])
    beans = next(item for item in items if item["normalized_name"] == "black beans")
    onion = next(item for item in items if item["normalized_name"] == "yellow onion")
    store.set_item_status(onion["id"], "already_have")
    store.match_product(
        beans["id"],
        ProductMatchInput(
            upc="123", description="Beans", package_quantity=3, remember=False
        ),
    )
    cart, blockers = store.cart_items(plan["id"], "PICKUP")
    assert blockers == []
    assert cart[0]["upc"] == "123"
    assert cart[0]["quantity"] == 3


def test_update_plan_regenerates_and_preserves_choices_for_review(
    store: Phase1Store,
) -> None:
    created = store.save_recipe(recipe())
    plan = store.create_plan(
        MealPlanInput(
            week_start=date(2026, 8, 10),
            entries=[PlanEntryInput(recipe_id=created["id"], planned_servings=4)],
        )
    )
    items = store.shopping_list(plan["id"])
    beans = next(item for item in items if item["normalized_name"] == "black beans")
    onion = next(item for item in items if item["normalized_name"] == "yellow onion")
    store.match_product(
        beans["id"],
        ProductMatchInput(
            upc="123", description="Beans", package_quantity=2, remember=False
        ),
    )
    store.set_item_status(onion["id"], "already_have")

    store.update_plan(
        plan["id"],
        MealPlanInput(
            week_start=date(2026, 8, 17),
            entries=[PlanEntryInput(recipe_id=created["id"], planned_servings=8)],
        ),
    )
    regenerated = store.shopping_list(plan["id"])
    beans = next(item for item in regenerated if item["normalized_name"] == "black beans")
    onion = next(item for item in regenerated if item["normalized_name"] == "yellow onion")
    assert beans["quantity"] == 4
    assert beans["matched_upc"] == "123"
    assert beans["package_quantity"] == 2
    assert beans["status"] == "needs_confirmation"
    assert onion["status"] == "already_have"


def test_existing_database_migrates_package_quantity(tmp_path: Path) -> None:
    path = tmp_path / "old.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute(
            """CREATE TABLE shopping_items (
               id TEXT PRIMARY KEY, meal_plan_id TEXT, normalized_name TEXT,
               display_name TEXT, quantity REAL, unit TEXT, status TEXT,
               source_recipes TEXT, matched_upc TEXT, matched_description TEXT,
               matched_brand TEXT, matched_size TEXT, updated_at TEXT)"""
        )
        db.execute(
            """CREATE TABLE plan_entries (
               id TEXT PRIMARY KEY, meal_plan_id TEXT, recipe_id TEXT,
               position INTEGER, planned_servings INTEGER)"""
        )
    Phase1Store(path)
    with sqlite3.connect(path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(shopping_items)")}
        plan_columns = {row[1] for row in db.execute("PRAGMA table_info(plan_entries)")}
        version = db.execute("PRAGMA user_version").fetchone()[0]
    assert "package_quantity" in columns
    assert "planned_date" in plan_columns
    assert version == 3


def test_export_contains_portable_user_data(store: Phase1Store) -> None:
    store.save_recipe(recipe())
    exported = store.export_data()
    assert exported["format"] == "meal-planning-export-v1"
    assert exported["data"]["recipes"][0]["title"] == "Tacos"
    assert "product_preferences" in exported["data"]


def test_recipe_edit_regenerates_affected_plans(store: Phase1Store) -> None:
    created = store.save_recipe(recipe())
    plan = store.create_plan(
        MealPlanInput(
            week_start=date(2026, 8, 10),
            entries=[PlanEntryInput(recipe_id=created["id"], planned_servings=4)],
        )
    )
    old_items = store.shopping_list(plan["id"])
    beans = next(item for item in old_items if item["normalized_name"] == "black beans")
    store.match_product(
        beans["id"], ProductMatchInput(upc="123", description="Beans", remember=False)
    )

    edited = recipe()
    edited.ingredients[1].quantity = 3
    edited.ingredients.append(IngredientInput(name="Lime", quantity=2, unit="item"))
    store.save_recipe(edited, created["id"])

    new_items = store.shopping_list(plan["id"])
    beans = next(item for item in new_items if item["normalized_name"] == "black beans")
    assert beans["quantity"] == 3
    assert beans["matched_upc"] == "123"
    assert beans["status"] == "needs_confirmation"
    assert any(item["normalized_name"] == "lime" for item in new_items)


def test_duplicate_week_is_rejected(store: Phase1Store) -> None:
    created = store.save_recipe(recipe())
    payload = MealPlanInput(
        week_start=date(2026, 8, 10),
        entries=[PlanEntryInput(recipe_id=created["id"], planned_servings=4)],
    )
    store.create_plan(payload)
    with pytest.raises(ValueError, match="already exists"):
        store.create_plan(payload)


@pytest.mark.parametrize(
    ("field", "value"),
    [("title", "   "), ("ingredient_name", "\t"), ("unit", "  ")],
)
def test_whitespace_only_recipe_fields_are_rejected(field: str, value: str) -> None:
    payload = recipe()
    if field == "title":
        payload_data = payload.model_dump()
        payload_data["title"] = value
    else:
        payload_data = payload.model_dump()
        ingredient_key = "name" if field == "ingredient_name" else "unit"
        payload_data["ingredients"][0][ingredient_key] = value
    with pytest.raises(ValueError):
        RecipeInput.model_validate(payload_data)


def test_meal_dates_must_be_inside_selected_week() -> None:
    with pytest.raises(ValueError, match="within the selected week"):
        MealPlanInput(
            week_start=date(2026, 8, 10),
            entries=[
                PlanEntryInput(
                    recipe_id="recipe",
                    planned_servings=4,
                    planned_date=date(2026, 8, 17),
                )
            ],
        )


def test_scheduled_meal_date_roundtrips(store: Phase1Store) -> None:
    created = store.save_recipe(recipe())
    plan = store.create_plan(
        MealPlanInput(
            week_start=date(2026, 8, 10),
            entries=[
                PlanEntryInput(
                    recipe_id=created["id"],
                    planned_servings=4,
                    planned_date=date(2026, 8, 12),
                )
            ],
        )
    )
    assert plan["entries"][0]["planned_date"] == "2026-08-12"


def test_added_cart_item_cannot_be_reclassified_locally(store: Phase1Store) -> None:
    created = store.save_recipe(recipe())
    plan = store.create_plan(
        MealPlanInput(
            week_start=date(2026, 8, 10),
            entries=[PlanEntryInput(recipe_id=created["id"], planned_servings=4)],
        )
    )
    beans = next(
        item for item in store.shopping_list(plan["id"])
        if item["normalized_name"] == "black beans"
    )
    store.match_product(
        beans["id"], ProductMatchInput(upc="123", description="Beans", remember=False)
    )
    store.mark_cart_result([beans["id"]], True)
    with pytest.raises(ValueError, match="already added"):
        store.set_item_status(beans["id"], "skipped")

    saved_plan = store.get_plan(plan["id"])
    assert saved_plan is not None
    assert saved_plan["cart_submitted"] is True
    with pytest.raises(ValueError, match="cannot be edited"):
        store.update_plan(
            plan["id"],
            MealPlanInput(
                week_start=date(2026, 8, 10),
                entries=[PlanEntryInput(recipe_id=created["id"], planned_servings=8)],
            ),
        )

    # Editing the reusable recipe must not mutate the submitted plan snapshot.
    edited = recipe()
    edited.ingredients[1].quantity = 5
    store.save_recipe(edited, created["id"])
    frozen_beans = next(
        item for item in store.shopping_list(plan["id"])
        if item["normalized_name"] == "black beans"
    )
    assert frozen_beans["quantity"] == 2
    assert frozen_beans["status"] == "added_to_cart"
