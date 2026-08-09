# Phase 1 local workflow testing

Run the app and open `http://127.0.0.1:8765/`.

## Recipes

- [ ] Create a recipe with at least two structured ingredients.
- [ ] Mark a staple such as olive oil as **Check at home**.
- [ ] Edit the recipe and confirm the changes persist after page reload.

## Weekly plan and grocery aggregation

- [ ] Select one or more recipes and change planned servings.
- [ ] Create the week and open its generated grocery list.
- [ ] Confirm quantities scale by `planned servings / recipe servings`.
- [ ] Confirm identical ingredient names and units aggregate across recipes.
- [ ] Confirm unlike units remain separate items.

## Resolve the list

- [ ] Mark a home-check item **Already have** or **Need it**.
- [ ] Skip an unwanted item and test Undo.
- [ ] In Kroger, select a store by ZIP.
- [ ] Find and confirm a Kroger product for every needed item.
- [ ] Create another week containing the same ingredient and confirm the remembered UPC
      appears as **Needs confirmation**, not automatically confirmed.

## Cart handoff

- [ ] Review readiness; unresolved items appear as blockers.
- [ ] Resolve all blockers and confirm the cart is ready.
- [ ] Complete Kroger OAuth using `phase-0-testing.md`.
- [ ] Add confirmed products and verify them manually on kroger.com.
- [ ] Review package quantities in Kroger before checkout. Phase 1 intentionally adds one
      package per confirmed shopping item; package-size calculation is future work.
