"""
api_service.py - Live API integrations for HealthTrack Pro.

APIs used:
  1. Open Food Facts  — completely free, no key required
  2. Nutritionix      — free tier (requires API key)
  3. Spoonacular      — free tier (requires API key)

Keys are stored in data/api_keys.json (auto-created on first run).
All network calls run in background threads so the GUI never freezes.
"""

import json
import os
import threading
import urllib.request
import urllib.parse
import urllib.error
from typing import Callable

# ── Key storage ───────────────────────────────────────────────────────────────
ROOT         = os.path.dirname(os.path.abspath(__file__))
KEYS_PATH    = os.path.join(ROOT, "data", "api_keys.json")

_DEFAULT_KEYS = {
    "nutritionix_app_id":  "",
    "nutritionix_app_key": "",
    "spoonacular_key":     "",
}


def load_keys() -> dict:
    os.makedirs(os.path.dirname(KEYS_PATH), exist_ok=True)
    if not os.path.exists(KEYS_PATH):
        save_keys(_DEFAULT_KEYS)
        return dict(_DEFAULT_KEYS)
    try:
        with open(KEYS_PATH) as f:
            data = json.load(f)
        # Merge so new keys added in future versions appear automatically
        merged = {**_DEFAULT_KEYS, **data}
        return merged
    except Exception:
        return dict(_DEFAULT_KEYS)


def save_keys(keys: dict) -> None:
    os.makedirs(os.path.dirname(KEYS_PATH), exist_ok=True)
    with open(KEYS_PATH, "w") as f:
        json.dump(keys, f, indent=2)


def _get(url: str, headers: dict | None = None, timeout: int = 8) -> dict | list:
    """Minimal HTTP GET returning parsed JSON. Raises on failure."""
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def _async(fn: Callable, *args, callback: Callable, error_callback: Callable):
    """Run fn(*args) in a thread; call callback(result) or error_callback(str) on main."""
    def _run():
        try:
            result = fn(*args)
            callback(result)
        except Exception as exc:
            error_callback(str(exc))
    threading.Thread(target=_run, daemon=True).start()


# ══════════════════════════════════════════════════════════════════════════════
#  1. OPEN FOOD FACTS  (no key required)
# ══════════════════════════════════════════════════════════════════════════════
#  Docs: https://world.openfoodfacts.org/data

OFF_SEARCH = "https://world.openfoodfacts.org/cgi/search.pl"


def _parse_off_product(p: dict) -> dict | None:
    """Extract a clean nutrition dict from one Open Food Facts product."""
    n = p.get("nutriments", {})
    name = (
        p.get("product_name_en")
        or p.get("product_name")
        or ""
    ).strip()
    if not name:
        return None
    return {
        "source":     "Open Food Facts",
        "food_name":  name,
        "brand":      p.get("brands", "").split(",")[0].strip(),
        "calories":   round(float(n.get("energy-kcal_100g") or n.get("energy-kcal") or 0), 1),
        "protein_g":  round(float(n.get("proteins_100g")    or 0), 1),
        "carbs_g":    round(float(n.get("carbohydrates_100g") or 0), 1),
        "fats_g":     round(float(n.get("fat_100g")          or 0), 1),
        "serving":    p.get("serving_size") or "100g",
    }


def search_open_food_facts(query: str, max_results: int = 20) -> list[dict]:
    """Search Open Food Facts; return list of parsed food dicts."""
    params = urllib.parse.urlencode({
        "search_terms":   query,
        "search_simple":  1,
        "action":         "process",
        "json":           1,
        "page_size":      max_results,
        "fields": "product_name,product_name_en,brands,nutriments,serving_size",
    })
    url  = f"{OFF_SEARCH}?{params}"
    data = _get(url, headers={"User-Agent": "HealthTrackPro/1.0"})
    products = data.get("products", [])
    results = []
    for p in products:
        parsed = _parse_off_product(p)
        if parsed and parsed["calories"] > 0:
            results.append(parsed)
    return results[:max_results]


def search_open_food_facts_async(query: str, callback: Callable,
                                 error_callback: Callable,
                                 max_results: int = 20):
    _async(search_open_food_facts, query, max_results,
           callback=callback, error_callback=error_callback)


# ══════════════════════════════════════════════════════════════════════════════
#  2. NUTRITIONIX  (free key — https://developer.nutritionix.com)
# ══════════════════════════════════════════════════════════════════════════════
#  Free tier: 500 calls/day

NX_SEARCH   = "https://trackapi.nutritionix.com/v2/search/instant"
NX_NUTRIENT = "https://trackapi.nutritionix.com/v2/nutrients"


def _nx_headers() -> dict:
    keys = load_keys()
    return {
        "x-app-id":  keys["nutritionix_app_id"],
        "x-app-key": keys["nutritionix_app_key"],
        "Content-Type": "application/json",
    }


def search_nutritionix(query: str, max_results: int = 20) -> list[dict]:
    """
    Two-step Nutritionix search:
      1. Instant search → branded + common food names
      2. Nutrients call  → get macros for the top common results
    Returns merged list of parsed food dicts.
    """
    keys = load_keys()
    if not keys["nutritionix_app_id"] or not keys["nutritionix_app_key"]:
        raise ValueError("Nutritionix API keys not configured.")

    headers = _nx_headers()
    params  = urllib.parse.urlencode({"query": query, "branded": "true",
                                      "common": "true", "detailed": "true"})
    data    = _get(f"{NX_SEARCH}?{params}", headers=headers)

    results = []

    # ── Branded items (already have full nutrients) ────────────────────────────
    for item in data.get("branded", [])[:max_results // 2]:
        results.append({
            "source":    "Nutritionix",
            "food_name": item.get("food_name", ""),
            "brand":     item.get("brand_name", ""),
            "calories":  round(float(item.get("nf_calories") or 0), 1),
            "protein_g": round(float(item.get("nf_protein")  or 0), 1),
            "carbs_g":   round(float(item.get("nf_total_carbohydrate") or 0), 1),
            "fats_g":    round(float(item.get("nf_total_fat") or 0), 1),
            "serving":   (item.get("serving_qty", "")
                          and f"{item['serving_qty']} {item.get('serving_unit','')}".strip())
                         or "1 serving",
        })

    # ── Common items (need a nutrients call) ──────────────────────────────────
    common_names = [i["food_name"] for i in data.get("common", [])[:8]]
    if common_names:
        try:
            payload = json.dumps({"query": ", ".join(common_names)}).encode()
            req     = urllib.request.Request(NX_NUTRIENT, data=payload, headers=headers,
                                             method="POST")
            with urllib.request.urlopen(req, timeout=8) as resp:
                nutrient_data = json.loads(resp.read().decode())
            for item in nutrient_data.get("foods", []):
                results.append({
                    "source":    "Nutritionix",
                    "food_name": item.get("food_name", "").title(),
                    "brand":     "Common",
                    "calories":  round(float(item.get("nf_calories") or 0), 1),
                    "protein_g": round(float(item.get("nf_protein")  or 0), 1),
                    "carbs_g":   round(float(item.get("nf_total_carbohydrate") or 0), 1),
                    "fats_g":    round(float(item.get("nf_total_fat") or 0), 1),
                    "serving":   (f"{item.get('serving_qty','')} "
                                  f"{item.get('serving_unit','')}").strip() or "1 serving",
                })
        except Exception:
            pass  # Nutrient call failed — return branded results only

    return [r for r in results if r["calories"] > 0][:max_results]


def search_nutritionix_async(query: str, callback: Callable,
                             error_callback: Callable, max_results: int = 20):
    _async(search_nutritionix, query, max_results,
           callback=callback, error_callback=error_callback)


# ── Exercise calorie burn (Nutritionix NLP endpoint) ──────────────────────────

NX_EXERCISE = "https://trackapi.nutritionix.com/v2/natural/exercise"


def get_exercise_calories(exercise_query: str, weight_kg: float,
                          age: int, gender: str) -> list[dict]:
    """
    Natural-language exercise query → list of dicts with
    {name, duration_min, calories_burned}.
    Example query: "ran 5km and did 20 pushups"
    """
    keys = load_keys()
    if not keys["nutritionix_app_id"] or not keys["nutritionix_app_key"]:
        raise ValueError("Nutritionix API keys not configured.")

    payload = json.dumps({
        "query":       exercise_query,
        "weight_kg":   weight_kg,
        "height_cm":   170,
        "age":         age,
        "gender":      gender.lower(),
    }).encode()

    req = urllib.request.Request(
        NX_EXERCISE, data=payload,
        headers={**_nx_headers()},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode())

    results = []
    for ex in data.get("exercises", []):
        results.append({
            "name":          ex.get("name", "").title(),
            "duration_min":  round(float(ex.get("duration_min") or 0), 1),
            "calories_burned": round(float(ex.get("nf_calories") or 0), 1),
            "met":           ex.get("met", ""),
        })
    return results


def get_exercise_calories_async(query: str, weight_kg: float, age: int,
                                gender: str, callback: Callable,
                                error_callback: Callable):
    _async(get_exercise_calories, query, weight_kg, age, gender,
           callback=callback, error_callback=error_callback)


# ══════════════════════════════════════════════════════════════════════════════
#  3. SPOONACULAR  (free key — https://spoonacular.com/food-api)
# ══════════════════════════════════════════════════════════════════════════════
#  Free tier: 150 calls/day

SP_SEARCH      = "https://api.spoonacular.com/food/ingredients/search"
SP_INFO        = "https://api.spoonacular.com/food/ingredients/{id}/information"
SP_RECIPE_SEARCH = "https://api.spoonacular.com/recipes/complexSearch"
SP_RECIPE_INFO   = "https://api.spoonacular.com/recipes/{id}/nutritionWidget.json"


def _sp_key() -> str:
    keys = load_keys()
    k = keys.get("spoonacular_key", "")
    if not k:
        raise ValueError("Spoonacular API key not configured.")
    return k


def search_spoonacular_ingredients(query: str, max_results: int = 20) -> list[dict]:
    """
    Search Spoonacular ingredient database → basic nutrition per 100g.
    Two-step: search IDs → batch info calls for macros.
    """
    api_key = _sp_key()
    params  = urllib.parse.urlencode({
        "query":    query,
        "number":   min(max_results, 10),  # keep daily quota low
        "apiKey":   api_key,
        "metaInformation": "true",
    })
    data  = _get(f"{SP_SEARCH}?{params}")
    items = data.get("results", [])

    results = []
    for item in items:
        try:
            info_url = (SP_INFO.format(id=item["id"])
                        + f"?amount=100&unit=grams&apiKey={api_key}")
            info = _get(info_url)
            n    = {n["name"]: n["amount"]
                    for n in info.get("nutrition", {}).get("nutrients", [])}
            results.append({
                "source":    "Spoonacular",
                "food_name": info.get("name", item.get("name", "")).title(),
                "brand":     "Ingredient",
                "calories":  round(float(n.get("Calories", 0)), 1),
                "protein_g": round(float(n.get("Protein",  0)), 1),
                "carbs_g":   round(float(n.get("Carbohydrates", 0)), 1),
                "fats_g":    round(float(n.get("Fat", 0)), 1),
                "serving":   "100g",
            })
        except Exception:
            continue
    return [r for r in results if r["calories"] > 0]


def search_spoonacular_async(query: str, callback: Callable,
                             error_callback: Callable, max_results: int = 20):
    _async(search_spoonacular_ingredients, query, max_results,
           callback=callback, error_callback=error_callback)


def get_recipes_for_goal(goal: str, max_results: int = 6) -> list[dict]:
    """
    Fetch recipes matched to the user's health goal.
    goal: 'weight_loss' | 'muscle_gain' | 'maintenance'
    Returns list of {title, calories, protein_g, carbs_g, fats_g, ready_in_minutes, url}
    """
    api_key = _sp_key()
    diet_map = {
        "weight_loss": "lowcalorie",
        "muscle_gain": "highprotein",
        "maintenance": "",
    }
    sort_map = {
        "weight_loss": "calories",
        "muscle_gain": "protein",
        "maintenance": "popularity",
    }
    params = {
        "number":          max_results,
        "addRecipeNutrition": "true",
        "sort":            sort_map.get(goal, "popularity"),
        "apiKey":          api_key,
        "instructionsRequired": "true",
    }
    diet = diet_map.get(goal, "")
    if diet:
        params["diet"] = diet

    url  = f"{SP_RECIPE_SEARCH}?{urllib.parse.urlencode(params)}"
    data = _get(url)

    results = []
    for r in data.get("results", []):
        n_list = (r.get("nutrition") or {}).get("nutrients", [])
        n      = {x["name"]: x["amount"] for x in n_list}
        results.append({
            "title":            r.get("title", ""),
            "calories":         round(float(n.get("Calories",      0)), 1),
            "protein_g":        round(float(n.get("Protein",        0)), 1),
            "carbs_g":          round(float(n.get("Carbohydrates",  0)), 1),
            "fats_g":           round(float(n.get("Fat",            0)), 1),
            "ready_in_minutes": r.get("readyInMinutes", "?"),
            "servings":         r.get("servings", 1),
            "url":              r.get("sourceUrl", ""),
            "image":            r.get("image", ""),
        })
    return results


def get_recipes_async(goal: str, callback: Callable,
                      error_callback: Callable, max_results: int = 6):
    _async(get_recipes_for_goal, goal, max_results,
           callback=callback, error_callback=error_callback)


# ══════════════════════════════════════════════════════════════════════════════
#  UNIFIED SEARCH  (tries all configured APIs in parallel)
# ══════════════════════════════════════════════════════════════════════════════

def search_all_apis(query: str, callback: Callable,
                    error_callback: Callable, max_per_source: int = 10):
    """
    Search Open Food Facts (always), plus Nutritionix and Spoonacular
    if their keys are configured. Results from all sources are merged
    and delivered to callback(list[dict]) once all threads complete.
    """
    keys    = load_keys()
    sources = ["openfoodfacts"]
    if keys["nutritionix_app_id"] and keys["nutritionix_app_key"]:
        sources.append("nutritionix")
    if keys["spoonacular_key"]:
        sources.append("spoonacular")

    lock    = threading.Lock()
    all_res: list[dict] = []
    done    = [0]
    total   = len(sources)
    errors  = []

    def _on_result(items: list[dict]):
        with lock:
            all_res.extend(items)
            done[0] += 1
            if done[0] == total:
                if all_res:
                    callback(all_res)
                else:
                    error_callback("No results found. " + " | ".join(errors))

    def _on_error(msg: str):
        with lock:
            errors.append(msg)
            done[0] += 1
            if done[0] == total:
                if all_res:
                    callback(all_res)
                else:
                    error_callback("No results found. " + " | ".join(errors))

    for source in sources:
        if source == "openfoodfacts":
            search_open_food_facts_async(query, _on_result, _on_error, max_per_source)
        elif source == "nutritionix":
            search_nutritionix_async(query, _on_result, _on_error, max_per_source)
        elif source == "spoonacular":
            search_spoonacular_async(query, _on_result, _on_error, max_per_source)
