from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any

# Expects data/ next to app/ (twiggy-genie/data/)
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
RESTAURANTS_PATH = DATA_DIR / "restaurants.json"
DISHES_PATH = DATA_DIR / "dishes.json"
INTENTS_PATH = DATA_DIR / "intents.json"

# Average urban delivery speed in km/h used for travel-time estimation
DEFAULT_AVG_SPEED_KMH = 20.0
# Minimum pickup/handover buffer added to travel time (minutes)
DEFAULT_HANDOVER_MINUTES = 5


def _load_json(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"Seed file not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_restaurants() -> dict[str, dict[str, Any]]:
    """Return restaurants keyed strictly by their original ID (e.g. 'R001')."""
    rows = _load_json(RESTAURANTS_PATH)
    return {row["id"]: row for row in rows}


@lru_cache(maxsize=1)
def load_dishes() -> dict[str, dict[str, Any]]:
    """Return dishes keyed strictly by their original ID (e.g. 'D0001')."""
    rows = _load_json(DISHES_PATH)
    return {row["id"]: row for row in rows}


@lru_cache(maxsize=1)
def load_dishes_by_restaurant() -> dict[str, list[dict[str, Any]]]:
    """Group dishes by restaurant_id while preserving original dish IDs."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for dish in load_dishes().values():
        grouped.setdefault(dish["restaurant_id"], []).append(dish)
    return grouped


@lru_cache(maxsize=1)
def load_intents() -> list[dict[str, Any]]:
    """Return eval intents from intents.json."""
    return _load_json(INTENTS_PATH)


def get_restaurant(restaurant_id: str) -> dict[str, Any] | None:
    return load_restaurants().get(restaurant_id)


def get_dish(dish_id: str) -> dict[str, Any] | None:
    return load_dishes().get(dish_id)


def get_menu(restaurant_id: str) -> list[dict[str, Any]] | None:
    """Return all dishes for a restaurant, or None if the restaurant does not exist."""
    if restaurant_id not in load_restaurants():
        return None
    return load_dishes_by_restaurant().get(restaurant_id, [])


def is_restaurant_open(restaurant_id: str) -> bool:
    """Return True only if the restaurant exists and has is_open == True."""
    restaurant = get_restaurant(restaurant_id)
    return bool(restaurant and restaurant.get("is_open", False))


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in km between two lat/lng coordinates."""
    earth_radius_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return earth_radius_km * c


def estimate_delivery_eta(
    restaurant_id: str,
    prep_minutes: int,
    user_lat: float,
    user_lng: float,
    avg_speed_kmh: float = DEFAULT_AVG_SPEED_KMH,
    handover_minutes: int = DEFAULT_HANDOVER_MINUTES,
) -> dict[str, Any]:
    """
    Calculate delivery ETA = prep_minutes + travel time from restaurant lat/lng
    to the user's address (plus handover buffer).
    """
    restaurant = get_restaurant(restaurant_id)
    if restaurant is None:
        raise KeyError(f"Unknown restaurant_id: {restaurant_id}")

    distance_km = haversine_km(
        float(restaurant["lat"]),
        float(restaurant["lng"]),
        user_lat,
        user_lng,
    )
    travel_minutes = math.ceil((distance_km / avg_speed_kmh) * 60) + handover_minutes
    total_eta_minutes = int(prep_minutes) + travel_minutes

    return {
        "restaurant_id": restaurant_id,
        "distance_km": round(distance_km, 2),
        "prep_minutes": int(prep_minutes),
        "travel_minutes": travel_minutes,
        "eta_minutes": total_eta_minutes,
    }


def validate_can_order(restaurant_id: str, dish_id: str) -> tuple[bool, str]:
    """
    Verify that the restaurant exists, is open, and owns the requested dish.
    Returns (ok, reason).
    """
    restaurant = get_restaurant(restaurant_id)
    if restaurant is None:
        return False, f"Restaurant '{restaurant_id}' not found."
    if not restaurant.get("is_open", False):
        return False, f"Restaurant '{restaurant_id}' is currently closed."

    dish = get_dish(dish_id)
    if dish is None:
        return False, f"Dish '{dish_id}' not found."
    if dish["restaurant_id"] != restaurant_id:
        return (
            False,
            f"Dish '{dish_id}' does not belong to restaurant '{restaurant_id}'.",
        )

    return True, "ok"