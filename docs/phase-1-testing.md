# Phase 1 local workflow testing

Run the app and open `http://127.0.0.1:8765/`.

## Recipes

- [ ] Create a recipe with at least two structured ingredients.
- [ ] Mark a staple such as olive oil as **Check at home**.
- [ ] Edit the recipe and confirm the changes persist after page reload.
- [ ] After using a recipe in a plan, change an ingredient quantity and confirm the
      existing grocery list regenerates and requires product reconfirmation.

## Weekly plan and grocery aggregation

- [ ] Select one or more recipes and change planned servings.
- [ ] Assign each selected dinner to a day within the Monday–Sunday plan window.
- [ ] Confirm a date outside that week is rejected with a readable message.
- [ ] Create the week and open its generated grocery list.
- [ ] Edit the saved week, change servings, and confirm the grocery quantities regenerate.
- [ ] Confirm quantities scale by `planned servings / recipe servings`.
- [ ] Confirm identical ingredient names and units aggregate across recipes.
- [ ] Confirm unlike units remain separate items.

## Resolve the list

- [ ] Mark a home-check item **Already have** or **Need it**.
- [ ] Skip an unwanted item and test Undo.
- [ ] In Kroger, select a store by ZIP.
- [ ] Find and confirm a Kroger product for every needed item.
- [ ] Choose the number of Kroger packages needed and confirm it appears on the list.
- [ ] Create another week containing the same ingredient and confirm the remembered UPC
      appears as **Needs confirmation**, not automatically confirmed.

## Cart handoff

- [ ] Review readiness; unresolved items appear as blockers.
- [ ] Resolve all blockers and confirm the cart is ready.
- [ ] Download a JSON data backup from the Kroger tab and confirm it contains your recipe.
- [ ] Complete Kroger OAuth using `phase-0-testing.md`.
- [ ] Add confirmed products and verify them manually on kroger.com.
- [ ] If an add reports a failed or uncertain outcome, inspect Kroger before retrying; the
      app should refuse an automatic replay of the identical payload.
- [ ] Confirm Kroger receives the explicit package quantities selected in the local app.
- [ ] Review all package quantities again in Kroger before checkout.
- [ ] Confirm items recorded as **Added to cart** no longer offer Skip or product-edit
      controls in the local list.
- [ ] Confirm the saved week is labeled **Cart submitted** and no longer offers Edit.
