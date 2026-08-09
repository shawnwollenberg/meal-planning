"""Local-first Phase 1 meal planning domain and SQLite persistence."""

from __future__ import annotations

import re
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

ShoppingStatus = Literal[
    "needs_home_check",
    "already_have",
    "needs_product_match",
    "needs_confirmation",
    "confirmed",
    "skipped",
    "added_to_cart",
    "cart_failed",
]

UserShoppingStatus = Literal[
    "already_have",
    "needs_product_match",
    "needs_confirmation",
    "confirmed",
    "skipped",
]


def _id() -> str:
    return str(uuid.uuid4())


def _now() -> str:
    return datetime.now(UTC).isoformat()


def normalize_name(value: str) -> str:
    """Normalize whitespace/case without pretending unlike ingredients are equivalent."""
    return re.sub(r"\s+", " ", value.strip().lower())


class IngredientInput(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    quantity: float = Field(gt=0, le=10000)
    unit: str = Field(default="item", min_length=1, max_length=40)
    notes: str = Field(default="", max_length=300)
    check_at_home: bool = False

    @field_validator("name", "unit", "notes")
    @classmethod
    def strip_text(cls, value: str, info: Any) -> str:
        stripped = value.strip()
        if not stripped and info.field_name != "notes":
            raise ValueError("Value cannot be blank")
        return stripped


class RecipeInput(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    servings: int = Field(ge=1, le=100)
    ingredients: list[IngredientInput] = Field(min_length=1)
    instructions: str = Field(default="", max_length=20000)

    @field_validator("title", "instructions")
    @classmethod
    def strip_text(cls, value: str, info: Any) -> str:
        stripped = value.strip()
        if not stripped and info.field_name != "instructions":
            raise ValueError("Value cannot be blank")
        return stripped


class PlanEntryInput(BaseModel):
    recipe_id: str
    planned_servings: int = Field(ge=1, le=100)
    planned_date: date | None = None


class MealPlanInput(BaseModel):
    week_start: date
    entries: list[PlanEntryInput] = Field(min_length=1)

    @model_validator(mode="after")
    def dates_belong_to_week(self) -> MealPlanInput:
        week_end = self.week_start + timedelta(days=6)
        outside = [
            entry.planned_date
            for entry in self.entries
            if entry.planned_date
            and not self.week_start <= entry.planned_date <= week_end
        ]
        if outside:
            raise ValueError("Every meal date must fall within the selected week")
        return self


class ItemStatusInput(BaseModel):
    status: UserShoppingStatus


class ProductMatchInput(BaseModel):
    upc: str = Field(min_length=1, max_length=40)
    description: str = Field(min_length=1, max_length=300)
    brand: str = Field(default="", max_length=100)
    size: str = Field(default="", max_length=100)
    package_quantity: int = Field(default=1, ge=1, le=99)
    remember: bool = True

    @field_validator("upc", "description", "brand", "size")
    @classmethod
    def validate_product_text(cls, value: str, info: Any) -> str:
        stripped = value.strip()
        if info.field_name in {"upc", "description"} and not stripped:
            raise ValueError("Value cannot be blank")
        return stripped


class CartPrepareInput(BaseModel):
    modality: Literal["PICKUP", "DELIVERY"] = "PICKUP"


class Phase1Store:
    """Small repository for one local household; no ORM or cloud dependencies."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self.connect() as db:
            db.executescript(
                """
                PRAGMA journal_mode = WAL;
                CREATE TABLE IF NOT EXISTS recipes (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, servings INTEGER NOT NULL,
                    instructions TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ingredients (
                    id TEXT PRIMARY KEY, recipe_id TEXT NOT NULL REFERENCES recipes(id)
                    ON DELETE CASCADE, position INTEGER NOT NULL, name TEXT NOT NULL,
                    normalized_name TEXT NOT NULL, quantity REAL NOT NULL, unit TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '', check_at_home INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS meal_plans (
                    id TEXT PRIMARY KEY, week_start TEXT NOT NULL, created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS plan_entries (
                    id TEXT PRIMARY KEY, meal_plan_id TEXT NOT NULL REFERENCES meal_plans(id)
                    ON DELETE CASCADE, recipe_id TEXT NOT NULL REFERENCES recipes(id),
                    position INTEGER NOT NULL, planned_servings INTEGER NOT NULL,
                    planned_date TEXT
                );
                CREATE TABLE IF NOT EXISTS shopping_items (
                    id TEXT PRIMARY KEY, meal_plan_id TEXT NOT NULL REFERENCES meal_plans(id)
                    ON DELETE CASCADE, normalized_name TEXT NOT NULL, display_name TEXT NOT NULL,
                    quantity REAL NOT NULL, unit TEXT NOT NULL, status TEXT NOT NULL,
                    source_recipes TEXT NOT NULL, matched_upc TEXT, matched_description TEXT,
                    matched_brand TEXT, matched_size TEXT,
                    package_quantity INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL,
                    UNIQUE(meal_plan_id, normalized_name, unit)
                );
                CREATE TABLE IF NOT EXISTS product_preferences (
                    normalized_name TEXT PRIMARY KEY, upc TEXT NOT NULL, description TEXT NOT NULL,
                    brand TEXT NOT NULL DEFAULT '', size TEXT NOT NULL DEFAULT '',
                    confirmed_at TEXT NOT NULL
                );
                """
            )
            columns = {
                row["name"] for row in db.execute("PRAGMA table_info(shopping_items)")
            }
            if "package_quantity" not in columns:
                db.execute(
                    """ALTER TABLE shopping_items ADD COLUMN package_quantity INTEGER
                       NOT NULL DEFAULT 1"""
                )
            plan_columns = {
                row["name"] for row in db.execute("PRAGMA table_info(plan_entries)")
            }
            if "planned_date" not in plan_columns:
                db.execute("ALTER TABLE plan_entries ADD COLUMN planned_date TEXT")
            db.execute("PRAGMA user_version = 3")

    def export_data(self) -> dict[str, Any]:
        """Return a portable, read-only snapshot of all user-authored Phase 1 data."""
        tables = (
            "recipes",
            "ingredients",
            "meal_plans",
            "plan_entries",
            "shopping_items",
            "product_preferences",
        )
        with self.connect() as db:
            return {
                "format": "meal-planning-export-v1",
                "exported_at": _now(),
                "data": {
                    table: [dict(row) for row in db.execute(f"SELECT * FROM {table}")]
                    for table in tables
                },
            }

    def list_recipes(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute("SELECT id FROM recipes ORDER BY title COLLATE NOCASE").fetchall()
            return [self._recipe(db, row["id"]) for row in rows]

    def get_recipe(self, recipe_id: str) -> dict[str, Any] | None:
        with self.connect() as db:
            row = db.execute("SELECT id FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
            return self._recipe(db, recipe_id) if row else None

    def save_recipe(self, recipe: RecipeInput, recipe_id: str | None = None) -> dict[str, Any]:
        now = _now()
        with self.connect() as db:
            affected_plans: list[str] = []
            if recipe_id:
                found = db.execute("SELECT id FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
                if not found:
                    raise KeyError(recipe_id)
                affected_plans = [
                    row["meal_plan_id"]
                    for row in db.execute(
                        "SELECT DISTINCT meal_plan_id FROM plan_entries WHERE recipe_id=?",
                        (recipe_id,),
                    )
                ]
                db.execute(
                    """UPDATE recipes SET title=?, servings=?, instructions=?, updated_at=?
                       WHERE id=?""",
                    (recipe.title, recipe.servings, recipe.instructions, now, recipe_id),
                )
                db.execute("DELETE FROM ingredients WHERE recipe_id = ?", (recipe_id,))
            else:
                recipe_id = _id()
                db.execute(
                    "INSERT INTO recipes VALUES (?, ?, ?, ?, ?, ?)",
                    (recipe_id, recipe.title, recipe.servings, recipe.instructions, now, now),
                )
            for position, ingredient in enumerate(recipe.ingredients):
                db.execute(
                    "INSERT INTO ingredients VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (_id(), recipe_id, position, ingredient.name, normalize_name(ingredient.name),
                     ingredient.quantity, ingredient.unit.lower(), ingredient.notes,
                     int(ingredient.check_at_home)),
                )
            for plan_id in affected_plans:
                if not self._plan_has_cart_additions(db, plan_id):
                    self._regenerate_plan_preserving(db, plan_id)
            return self._recipe(db, recipe_id)

    def delete_recipe(self, recipe_id: str) -> bool:
        with self.connect() as db:
            try:
                cursor = db.execute("DELETE FROM recipes WHERE id = ?", (recipe_id,))
            except sqlite3.IntegrityError as exc:
                raise ValueError("Recipe is used by a meal plan") from exc
            return cursor.rowcount > 0

    def _recipe(self, db: sqlite3.Connection, recipe_id: str) -> dict[str, Any]:
        recipe = db.execute("SELECT * FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
        if not recipe:
            raise KeyError(recipe_id)
        ingredients = db.execute(
            "SELECT * FROM ingredients WHERE recipe_id = ? ORDER BY position", (recipe_id,)
        ).fetchall()
        result = dict(recipe)
        result["ingredients"] = [
            {**dict(row), "check_at_home": bool(row["check_at_home"])} for row in ingredients
        ]
        return result

    def create_plan(self, plan: MealPlanInput) -> dict[str, Any]:
        plan_id, now = _id(), _now()
        with self.connect() as db:
            if db.execute(
                "SELECT id FROM meal_plans WHERE week_start=?", (plan.week_start.isoformat(),)
            ).fetchone():
                raise ValueError("A meal plan already exists for this week")
            recipe_ids = {row["id"] for row in db.execute("SELECT id FROM recipes")}
            if any(entry.recipe_id not in recipe_ids for entry in plan.entries):
                raise ValueError("Meal plan references an unknown recipe")
            db.execute(
                "INSERT INTO meal_plans VALUES (?, ?, ?, ?)",
                (plan_id, plan.week_start.isoformat(), now, now),
            )
            for position, entry in enumerate(plan.entries):
                db.execute(
                    """INSERT INTO plan_entries
                       (id, meal_plan_id, recipe_id, position, planned_servings, planned_date)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (
                        _id(), plan_id, entry.recipe_id, position, entry.planned_servings,
                        entry.planned_date.isoformat() if entry.planned_date else None,
                    ),
                )
            self._generate_shopping_list(db, plan_id)
            return self._plan(db, plan_id)

    def update_plan(self, plan_id: str, plan: MealPlanInput) -> dict[str, Any]:
        """Replace plan entries and regenerate groceries while preserving safe choices."""
        with self.connect() as db:
            if not db.execute("SELECT id FROM meal_plans WHERE id=?", (plan_id,)).fetchone():
                raise KeyError(plan_id)
            if self._plan_has_cart_additions(db, plan_id):
                raise ValueError(
                    "A plan cannot be edited after items were added to Kroger"
                )
            recipe_ids = {row["id"] for row in db.execute("SELECT id FROM recipes")}
            if any(entry.recipe_id not in recipe_ids for entry in plan.entries):
                raise ValueError("Meal plan references an unknown recipe")
            clash = db.execute(
                "SELECT id FROM meal_plans WHERE week_start=? AND id<>?",
                (plan.week_start.isoformat(), plan_id),
            ).fetchone()
            if clash:
                raise ValueError("A meal plan already exists for this week")
            db.execute(
                "UPDATE meal_plans SET week_start=?, updated_at=? WHERE id=?",
                (plan.week_start.isoformat(), _now(), plan_id),
            )
            db.execute("DELETE FROM plan_entries WHERE meal_plan_id=?", (plan_id,))
            for position, entry in enumerate(plan.entries):
                db.execute(
                    """INSERT INTO plan_entries
                       (id, meal_plan_id, recipe_id, position, planned_servings, planned_date)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (
                        _id(), plan_id, entry.recipe_id, position, entry.planned_servings,
                        entry.planned_date.isoformat() if entry.planned_date else None,
                    ),
                )
            self._regenerate_plan_preserving(db, plan_id)
            return self._plan(db, plan_id)

    def _regenerate_plan_preserving(self, db: sqlite3.Connection, plan_id: str) -> None:
        prior = {
            (row["normalized_name"], row["unit"]): dict(row)
            for row in db.execute(
                "SELECT * FROM shopping_items WHERE meal_plan_id=?", (plan_id,)
            )
        }
        db.execute("DELETE FROM shopping_items WHERE meal_plan_id=?", (plan_id,))
        self._generate_shopping_list(db, plan_id, prior=prior)
        db.execute("UPDATE meal_plans SET updated_at=? WHERE id=?", (_now(), plan_id))

    @staticmethod
    def _plan_has_cart_additions(db: sqlite3.Connection, plan_id: str) -> bool:
        return db.execute(
            """SELECT 1 FROM shopping_items
               WHERE meal_plan_id=? AND status='added_to_cart' LIMIT 1""",
            (plan_id,),
        ).fetchone() is not None

    def list_plans(self) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute("SELECT id FROM meal_plans ORDER BY week_start DESC").fetchall()
            return [self._plan(db, row["id"]) for row in rows]

    def get_plan(self, plan_id: str) -> dict[str, Any] | None:
        with self.connect() as db:
            exists = db.execute("SELECT id FROM meal_plans WHERE id=?", (plan_id,)).fetchone()
            return self._plan(db, plan_id) if exists else None

    def delete_plan(self, plan_id: str) -> bool:
        with self.connect() as db:
            return db.execute("DELETE FROM meal_plans WHERE id=?", (plan_id,)).rowcount > 0

    def _plan(self, db: sqlite3.Connection, plan_id: str) -> dict[str, Any]:
        plan = db.execute("SELECT * FROM meal_plans WHERE id=?", (plan_id,)).fetchone()
        if not plan:
            raise KeyError(plan_id)
        entries = db.execute(
            """SELECT pe.*, r.title, r.servings recipe_servings FROM plan_entries pe
               JOIN recipes r ON r.id=pe.recipe_id WHERE pe.meal_plan_id=? ORDER BY pe.position""",
            (plan_id,),
        ).fetchall()
        result = dict(plan)
        result["entries"] = [dict(row) for row in entries]
        result["cart_submitted"] = self._plan_has_cart_additions(db, plan_id)
        return result

    def _generate_shopping_list(
        self,
        db: sqlite3.Connection,
        plan_id: str,
        *,
        prior: dict[tuple[str, str], dict[str, Any]] | None = None,
    ) -> None:
        rows = db.execute(
            """SELECT i.*, r.title, r.servings, pe.planned_servings
               FROM plan_entries pe JOIN recipes r ON r.id=pe.recipe_id
               JOIN ingredients i ON i.recipe_id=r.id WHERE pe.meal_plan_id=?
               ORDER BY pe.position, i.position""",
            (plan_id,),
        ).fetchall()
        aggregate: dict[tuple[str, str], dict[str, Any]] = {}
        for row in rows:
            key = (row["normalized_name"], row["unit"])
            item = aggregate.setdefault(key, {
                "display_name": row["name"], "quantity": 0.0, "unit": row["unit"],
                "home": False, "recipes": [],
            })
            item["quantity"] += row["quantity"] * row["planned_servings"] / row["servings"]
            item["home"] = item["home"] or bool(row["check_at_home"])
            if row["title"] not in item["recipes"]:
                item["recipes"].append(row["title"])
        for (normalized, unit), item in aggregate.items():
            preference = db.execute(
                "SELECT * FROM product_preferences WHERE normalized_name=?", (normalized,)
            ).fetchone()
            old = (prior or {}).get((normalized, unit))
            status = "needs_home_check" if item["home"] else "needs_product_match"
            values: tuple[Any, ...] = (None, None, None, None, 1)
            if old and old["status"] in {"already_have", "skipped"}:
                status = old["status"]
            elif old and old["matched_upc"] and not item["home"]:
                status = "needs_confirmation"
                values = (
                    old["matched_upc"], old["matched_description"], old["matched_brand"],
                    old["matched_size"], old["package_quantity"],
                )
            elif preference and not item["home"]:
                status = "needs_confirmation"
                values = (
                    preference["upc"], preference["description"], preference["brand"],
                    preference["size"], 1,
                )
            db.execute(
                """INSERT INTO shopping_items VALUES
                   (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (_id(), plan_id, normalized, item["display_name"], round(item["quantity"], 4),
                 unit, status, ", ".join(item["recipes"]), *values, _now()),
            )

    def shopping_list(self, plan_id: str) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                """SELECT * FROM shopping_items WHERE meal_plan_id=?
                   ORDER BY display_name COLLATE NOCASE""",
                (plan_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def set_item_status(self, item_id: str, status: UserShoppingStatus) -> dict[str, Any]:
        with self.connect() as db:
            row = db.execute("SELECT * FROM shopping_items WHERE id=?", (item_id,)).fetchone()
            if not row:
                raise KeyError(item_id)
            if row["status"] == "added_to_cart":
                raise ValueError(
                    "This item was already added to Kroger and cannot be changed locally"
                )
            if status == "confirmed" and not row["matched_upc"]:
                raise ValueError("Choose a Kroger product before confirming")
            db.execute("UPDATE shopping_items SET status=?, updated_at=? WHERE id=?",
                       (status, _now(), item_id))
            updated = db.execute(
                "SELECT * FROM shopping_items WHERE id=?", (item_id,)
            ).fetchone()
            return dict(updated)

    def match_product(self, item_id: str, match: ProductMatchInput) -> dict[str, Any]:
        with self.connect() as db:
            row = db.execute("SELECT * FROM shopping_items WHERE id=?", (item_id,)).fetchone()
            if not row:
                raise KeyError(item_id)
            db.execute(
                """UPDATE shopping_items SET matched_upc=?, matched_description=?, matched_brand=?,
                   matched_size=?, package_quantity=?, status='confirmed', updated_at=?
                   WHERE id=?""",
                (match.upc, match.description, match.brand, match.size,
                 match.package_quantity, _now(), item_id),
            )
            if match.remember:
                db.execute(
                    """INSERT INTO product_preferences VALUES (?, ?, ?, ?, ?, ?)
                       ON CONFLICT(normalized_name) DO UPDATE SET upc=excluded.upc,
                       description=excluded.description, brand=excluded.brand,
                       size=excluded.size, confirmed_at=excluded.confirmed_at""",
                    (row["normalized_name"], match.upc, match.description,
                     match.brand, match.size, _now()),
                )
            updated = db.execute(
                "SELECT * FROM shopping_items WHERE id=?", (item_id,)
            ).fetchone()
            return dict(updated)

    def cart_items(self, plan_id: str, modality: str) -> tuple[list[dict[str, Any]], list[str]]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM shopping_items WHERE meal_plan_id=? ORDER BY display_name",
                (plan_id,),
            ).fetchall()
        blockers = [row["display_name"] for row in rows if row["status"] not in
                    {"confirmed", "already_have", "skipped", "added_to_cart"}]
        items = [{"upc": row["matched_upc"], "quantity": row["package_quantity"],
                  "modality": modality,
                  "shopping_item_id": row["id"], "name": row["display_name"]}
                 for row in rows if row["status"] == "confirmed" and row["matched_upc"]]
        return items, blockers

    def mark_cart_result(self, item_ids: list[str], succeeded: bool) -> None:
        if not item_ids:
            return
        status = "added_to_cart" if succeeded else "cart_failed"
        with self.connect() as db:
            db.executemany("UPDATE shopping_items SET status=?, updated_at=? WHERE id=?",
                           [(status, _now(), item_id) for item_id in item_ids])
