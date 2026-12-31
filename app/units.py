"""Turning cups, servings and pounds into parts of a package."""
import re

GRAMS = {"lb": 453.59237, "oz": 28.349523, "g": 1.0}
NAMES = {"each": ("package", "packages"), "servings": ("serving", "servings"), "cups": ("cup", "cups"),
         "lb": ("lb", "lb"), "oz": ("oz", "oz"), "g": ("g", "g"), "gal": ("gallon", "gallons"),
         "rounds": ("round", "rounds")}


def per_package(p) -> dict:
    """How much one package holds, in every unit there's enough information for."""
    out = {"each": 1.0}
    if p["servings"]:
        out["servings"] = p["servings"]
        if p["serving_cups"]:
            out["cups"] = p["servings"] * p["serving_cups"]
    if p["net_g"]:
        out.update({u: p["net_g"] / g for u, g in GRAMS.items()})
    if p["gallons"]:
        out["gal"] = p["gallons"]
    if p["rounds"]:
        out["rounds"] = p["rounds"]
    return out


def say(amount: float, unit: str) -> str:
    amount = round(amount, 2)
    return f"{amount:g} {NAMES[unit][amount != 1]}"


def serving(p) -> str:
    """The label's serving size, or one worked out from the cups and weight."""
    if p["serving_size"] or p["category"] != "food":
        return p["serving_size"]
    cups = p["serving_cups"] and f"{ {.25: '1/4', .33: '1/3', .5: '1/2', .67: '2/3', .75: '3/4'}.get(round(p['serving_cups'], 2), format(p['serving_cups'], '.3g'))} cup{'s' * (p['serving_cups'] > 1)}"
    grams = p["net_g"] / p["servings"] if p["net_g"] and p["servings"] else 0
    metric = p["weight_unit"] in ("g", "kg")
    weight = grams and (f"{grams:.0f} g" if metric else f"{grams / GRAMS['oz']:.2g} oz")
    return f"{cups} (about {weight})" if cups and weight else cups or (f"about {weight}" if weight else "")


def weight_g(size: str) -> float | None:
    """Net weight from a package size such as "5 lb" or "15 oz (425 g)". Not fluid ounces or multipacks."""
    if re.search(r"\d\s*[x×*]\s*\d", size, re.I):
        return None
    m = re.search(r"(\d+(?:\.\d+)?|\.\d+)\s*(lb|pound|oz|ounce|kg|kilogram|g|gram)s?\b", size, re.I)
    if not m:
        return None
    unit = {"pound": "lb", "ounce": "oz", "kilogram": "kg", "gram": "g"}.get(m[2].lower(), m[2].lower())
    return round(float(m[1]) * {**GRAMS, "kg": 1000}[unit], 1) or None


def cups(serving: str) -> float | None:
    """Cups in a label's serving size, such as "1/4 cup (45 g)"."""
    m = re.search(r"(?:(\d+)\s+)?(\d+)\s*/\s*([1-9]\d*)\s*cup", serving, re.I)
    if m:
        return round(int(m[1] or 0) + int(m[2]) / int(m[3]), 4) or None
    m = re.search(r"(\d+(?:\.\d+)?|\.\d+)\s*cup", serving, re.I)
    return float(m[1]) or None if m else None
