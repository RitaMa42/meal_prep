# Recipe importer

Pulls recipe candidates from free recipe sites, works out the planner's fields, and writes a review
list. Nothing is added to `mealprep/data/recipes.json` until you choose.

| Source | Key | What it gives |
|---|---|---|
| [TheMealDB](https://www.themealdb.com/api.php) | none | dishes and ingredients with measures |
| [Spoonacular](https://spoonacular.com/food-api) | `SPOONACULAR_KEY` | adds nutrition, servings and time |
| [Edamam](https://developer.edamam.com/edamam-recipe-api) | `EDAMAM_APP_ID`, `EDAMAM_APP_KEY` | adds nutrition and ingredient weights |
| [USDA FoodData Central](https://fdc.nal.usda.gov/api-guide) | `FDC_API_KEY` | nutrition per ingredient, when the built-in table doesn't know it |

Run it from GitHub: **Actions → Import recipes → Run workflow**. Keys go in repository secrets, never in
code. The run saves `out/review.md` and `out/candidates.json` on a new `recipe-import-N` branch.

Or locally:

```
python tools/recipe_import/importer.py --sources themealdb --categories Chicken,Beef --limit 40
python tools/recipe_import/merge.py c001 c004 c010     # keep these
python -m pytest -q                                     # recipe and shopping-list checks
```

Fields no site has are estimated and flagged in the review: hands-on minutes, batch size, leftover days
(seafood 2, salads 1, soups, stews and curries 4, else 3), the fridge category of each ingredient, and
servings when a site doesn't say (from total calories, about 650 kcal a serving).
