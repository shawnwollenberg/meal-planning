"""Phase 1 recipe, planning, shopping-list, and preference behavior."""

from __future__ import annotations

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
        ProductMatchInput(upc="123", description="Beans", remember=False),
    )
    cart, blockers = store.cart_items(plan["id"], "PICKUP")
    assert blockers == []
    assert cart[0]["upc"] == "123"
    assert cart[0]["quantity"] == 1
