"""Map imported ingredient names onto the names the recipe file already uses.

Sites write the same food many ways ("onions", "red onions", "aubergine"). One name per food keeps
the shopping list short and the fridge page tidy, so imported ingredients are renamed here, put in
the right fridge category, and counted in pieces where the recipe file counts pieces (eggs, lemons).
"""
from __future__ import annotations

# imported name -> (name in the recipe file, fridge category)
SAME_AS = {
    "aubergine": ("eggplant", "vegetables"), "carrots": ("carrot", "vegetables"),
    "onions": ("onion", "vegetables"), "red onions": ("onion", "vegetables"), "red onion": ("onion", "vegetables"),
    "potatoes": ("potato", "vegetables"), "red potatoes": ("potato", "vegetables"),
    "mushrooms": ("mushrooms", "vegetables"), "prawns": ("shrimp (frozen)", "frozen"),
    "king prawns": ("shrimp (frozen)", "frozen"), "raw king prawns": ("shrimp (frozen)", "frozen"),
    "tiger prawns": ("shrimp (frozen)", "frozen"), "raw tiger prawns": ("shrimp (frozen)", "frozen"),
    "shrimp": ("shrimp (frozen)", "frozen"), "salmon": ("salmon fillet", "fish_raw"),
    "salmon fillets": ("salmon fillet", "fish_raw"), "fish fillet": ("cod fillet", "fish_raw"),
    "white fish": ("cod fillet", "fish_raw"), "white fish fillets": ("cod fillet", "fish_raw"),
    "egg": ("eggs", "eggs"), "egg yolks": ("eggs", "eggs"), "egg whites": ("eggs", "eggs"),
    "garlic clove": ("garlic", "vegetables"), "garlic cloves": ("garlic", "vegetables"),
    "minced garlic": ("garlic", "vegetables"), "spring onions": ("scallion", "herbs"),
    "spring onion": ("scallion", "herbs"), "green onions": ("scallion", "herbs"),
    "red pepper": ("bell pepper", "vegetables"), "green pepper": ("green pepper", "vegetables"),
    "pepper": ("bell pepper", "vegetables"), "red peppers": ("bell pepper", "vegetables"),
    "green chilli": ("fresh chilli", "vegetables"), "red chilli": ("fresh chilli", "vegetables"),
    "birds-eye chillies": ("fresh chilli", "vegetables"), "chillies": ("fresh chilli", "vegetables"),
    "coriander leaves": ("cilantro", "herbs"), "coriander": ("cilantro", "herbs"),
    "basil leaves": ("basil", "herbs"), "basil": ("basil", "herbs"), "kaffir lime leaves": ("lime leaves", "herbs"),
    "lemongrass stalks": ("lemongrass", "herbs"), "lemon juice": ("lemon", "fruit"), "lime juice": ("lime", "fruit"),
    "white cabbage": ("cabbage", "vegetables"), "plum tomatoes": ("tomato", "vegetables"),
    "tomatoes": ("tomato", "vegetables"), "cherry tomatoes": ("cherry tomatoes", "vegetables"),
    "chicken legs": ("chicken drumsticks", "poultry_raw"), "chicken thighs": ("chicken thigh", "poultry_raw"),
    "chicken breasts": ("chicken breast", "poultry_raw"), "lamb leg": ("lamb", "lamb_raw"),
    "lamb loin chops": ("lamb", "lamb_raw"), "lamb mince": ("lamb", "lamb_raw"), "minced lamb": ("lamb", "lamb_raw"),
    "minced beef": ("ground beef", "ground_meat_raw"), "beef mince": ("ground beef", "ground_meat_raw"),
    "pita bread": ("pita bread", "bread"), "double cream": ("cream", "dairy"), "single cream": ("cream", "dairy"),
    "heavy cream": ("cream", "dairy"), "natural yoghurt": ("greek yogurt", "dairy"), "yogurt": ("greek yogurt", "dairy"),
}
# Shelf-stable whatever the site's wording: spices, starches, jars, dried goods.
PANTRY_WORDS = ("ground ", "cayenne", "flakes", "starch", "cornflour", "cornstarch", "cordial", "peppadew",
                "black eyed peas", "banana leaves", "dried", "powder", "seeds", "stock", "sauce", "paste")
PIECE_G = {"eggs": 50, "lemon": 60, "lime": 45}
YOLK_G = 17


def normalize(item: str, qty: float, unit: str, category: str) -> tuple[str, float, str, str]:
    name = item.strip().lower()
    if any(w in name for w in PANTRY_WORDS):
        return name, qty, unit, "pantry"
    grams_each = YOLK_G if "yolk" in name or "white" in name and "egg" in name else None
    name, category = SAME_AS.get(name, (name, category))
    if name in PIECE_G and unit == "g":
        each = grams_each or PIECE_G[name]
        if "juice" in item.lower():
            each = 30  # about the juice of one lemon or lime
        qty, unit = max(0.25, round(qty / each * 4) / 4), "pcs"
    return name, round(qty, 1), unit, category
