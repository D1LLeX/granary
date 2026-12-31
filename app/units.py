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
