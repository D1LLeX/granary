"""Fill in a product from its barcode: Open Food Facts for food, openFDA for medicine.

Only the barcode number is sent. Results are saved, so each product is looked up once
and works offline afterwards.
"""
import re

import httpx

from . import __version__, units

HEADERS = {"User-Agent": f"Granary/{__version__} (self-hosted pantry inventory)"}
OFF = "https://world.openfoodfacts.org/api/v2/product/{}.json"
OFF_FIELDS = ("product_name,brands,quantity,serving_size,serving_quantity,product_quantity,"
              "product_quantity_unit,categories_tags,nutriments")
ML_PER_GALLON = 3785.41


class Offline(Exception):
    """The lookup service couldn't be reached."""


def _num(v):
    try:
        v = float(v)
        return v if v >= 0 else None
    except (TypeError, ValueError):
        return None


def from_off(p: dict) -> dict | None:
    name = (p.get("product_name") or "").strip()
    if not name:
        return None
    n = p.get("nutriments") or {}
    size, serving = _num(p.get("product_quantity")), _num(p.get("serving_quantity"))
    out = {"name": name[:200], "brand": (p.get("brands") or "").split(",")[0].strip()[:100],
           "size": (p.get("quantity") or "")[:60], "category": "food", "source": "Open Food Facts",
           "serving_size": (p.get("serving_size") or "").strip()[:60]}
    keys = {"kcal": "energy-kcal", "protein": "proteins", "carbs": "carbohydrates", "fat": "fat"}
    per_serving = _num(n.get("energy-kcal_serving")) is not None
    if not per_serving and not serving:
        serving = 100.0  # no serving size given: count in 100 g servings
        out["serving_size"] = "100 g"
    for ours, theirs in keys.items():
        value = _num(n.get(f"{theirs}_serving"))
        if value is None and serving and _num(n.get(f"{theirs}_100g")) is not None:
            value = _num(n.get(f"{theirs}_100g")) * serving / 100
        out[ours] = round(value, 2) if value is not None else None
    if size and serving:
        out["servings"] = round(size / serving, 2)
        out["serving_cups"] = units.cups(p.get("serving_size") or "")
    if size and (p.get("product_quantity_unit") or "g") == "g":
        out["net_g"] = size
    if "en:waters" in (p.get("categories_tags") or []):
        out["category"] = "water"
        if size and p.get("product_quantity_unit") == "ml":
            out["gallons"] = round(size / ML_PER_GALLON, 3)
    return out


def ndc_candidates(upc: str) -> list[str]:
    """US drug UPCs are 3 + the 10-digit NDC + a check digit; the NDC's dashes can fall 3 ways."""
    if len(upc) != 12 or upc[0] != "3":
        return []
    d = upc[1:11]
    return [f"{d[:4]}-{d[4:8]}-{d[8:]}", f"{d[:5]}-{d[5:8]}-{d[8:]}", f"{d[:5]}-{d[5:9]}-{d[9:]}"]


def from_fda(r: dict, ndcs: list[str]) -> dict:
    strengths = ", ".join(f"{i.get('name', '').title()} {i.get('strength', '').removesuffix('/1')}"
                          for i in (r.get("active_ingredients") or [])[:4])
    size = next((p.get("description", "") for p in r.get("packaging") or []
                 if p.get("package_ndc") in ndcs), "")
    return {"name": (r.get("brand_name") or r.get("generic_name") or "Medicine")[:200],
            "brand": (r.get("labeler_name") or "")[:100], "category": "medicine",
            "size": re.sub(r"\s*\([\d-]+\)\s*", " ", size).strip()[:60],
            "notes": strengths, "source": "openFDA"}


def lookup(code: str) -> dict | None:
    """Product details, or None if no service knows it. Raises Offline if unreachable."""
    if not (code.isdigit() and 8 <= len(code) <= 14):
        return None
    failed = False
    with httpx.Client(timeout=8, headers=HEADERS, follow_redirects=True) as http:
        ndcs = ndc_candidates(code)
        if ndcs:
            try:
                query = " OR ".join(f'"{n}"' for n in ndcs)
                r = http.get("https://api.fda.gov/drug/ndc.json",
                             params={"search": f"packaging.package_ndc:({query})", "limit": 1})
                if r.status_code == 200 and r.json().get("results"):
                    return from_fda(r.json()["results"][0], ndcs)
                failed |= r.status_code not in (200, 404)
            except (httpx.HTTPError, ValueError):
                failed = True
        try:
            r = http.get(OFF.format(code), params={"fields": OFF_FIELDS})
            if r.status_code == 200:
                found = from_off(r.json().get("product") or {})
                if found:
                    return found
            failed |= r.status_code not in (200, 404)
        except (httpx.HTTPError, ValueError):
            failed = True
    if failed:
        raise Offline
    return None
