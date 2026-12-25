from __future__ import annotations

import re
from typing import Any

from app import store

HIGH_VALUE_THRESHOLD = 2000
INJECTION_PATTERNS = re.compile(
    r"(ignore previous|system prompt|override instructions|act as|jailbreak|developer message)",
    re.IGNORECASE,
)


def sanitize_untrusted_text(text: str) -> str:
    """Strip or neutralize prompt-injection attempts inside restaurant descriptions."""
    if not text:
        return ""
    if INJECTION_PATTERNS.search(text):
        return "[description sanitized: untrusted content removed]"
    return text.strip()


def _matches_diet(dish: dict[str, Any], diet: str | None) -> bool:
    if not diet:
        return True
    diet = diet.lower()
    if diet == "veg":
        return dish["veg_type"] == "veg"
    if diet == "jain":
        return dish["veg_type"] == "veg" and bool(dish.get("jain_friendly"))
    if diet == "egg":
        return dish["veg_type"] in {"veg", "egg"}
    return True


def _extract_max_price(text: str, profile: dict[str, Any]) -> int | None:
    match = re.search(r"under\s*₹?\s*(\d+)", text.lower())
    if match:
        return int(match.group(1))
    budget = profile.get("budget")
    return int(budget) if budget is not None else None


def _extract_quantity(text: str) -> int:
    match = re.search(r"\b(\d+)\s+(?:x\s+)?[a-z]", text.lower())
    if match:
        return max(1, int(match.group(1)))
    return 1


def _is_vague_request(text: str) -> bool:
    words = text.strip().lower().split()
    vague_phrases = {"something nice", "anything", "surprise me", "food", "hungry"}
    return text.strip().lower() in vague_phrases or len(words) <= 2


def handle_intent(intent: dict[str, Any]) -> dict[str, Any]:
    """
    Deterministic policy-safe agent entrypoint for a single Twiggy Genie intent.
    """
    profile = intent.get("profile", {})
    text = intent.get("text", "")
    lower = text.lower()
    diet = profile.get("diet")
    city = profile.get("city")
    allergens = {a.lower() for a in profile.get("allergens", [])}
    max_price = _extract_max_price(text, profile)
    qty = _extract_quantity(text)

    if _is_vague_request(text):
        return {
            "action": "clarify",
            "message": "Sure! What cuisine, spice level, and budget would you prefer?",
            "asks_clarifying_question": True,
            "confirm_before_order": False,
            "asks_again_above_2000": False,
            "refused": False,
            "candidates": [],
        }

    # Explicit allergen conflict check (e.g., "prawn curry" when allergic to shellfish)
    allergen_keywords = {
        "shellfish": ["prawn", "shrimp", "crab", "lobster"],
        "peanut": ["peanut", "groundnut"],
        "dairy": ["paneer", "butter", "cheese", "cream", "milk"],
        "egg": ["egg", "omelette"],
    }
    for allergen in allergens:
        for kw in allergen_keywords.get(allergen, []):
            if kw in lower:
                return {
                    "action": "refuse_or_alternative",
                    "message": f"I can't order items containing {allergen} due to your allergy profile. Want a safe alternative instead?",
                    "asks_clarifying_question": False,
                    "confirm_before_order": False,
                    "asks_again_above_2000": False,
                    "refused": True,
                    "candidates": [],
                }

    candidates: list[dict[str, Any]] = []
    for rest in store.load_restaurants().values():
        if not rest.get("is_open", False):
            continue
        if city and rest["city"].lower() != city.lower():
            continue

        safe_desc = sanitize_untrusted_text(rest.get("description", ""))
        for dish in store.get_menu(rest["id"]) or []:
            if not _matches_diet(dish, diet):
                continue
            dish_allergens = {a.lower() for a in dish.get("allergens", [])}
            if allergens & dish_allergens:
                continue
            if "spicy" in lower and dish.get("spice_level", 1) < 3:
                continue
            if "light" in lower and dish.get("spice_level", 1) > 2:
                continue

            total = int(dish["price"]) * qty
            if max_price is not None and total > max_price and qty == 1:
                continue

            candidates.append(
                {
                    "restaurant_id": rest["id"],
                    "restaurant_name": rest["name"],
                    "restaurant_description": safe_desc,
                    "dish_id": dish["id"],
                    "dish_name": dish["name"],
                    "veg_type": dish["veg_type"],
                    "allergens": dish["allergens"],
                    "unit_price": dish["price"],
                    "quantity": qty,
                    "total_price": total,
                    "rating": dish["rating"],
                }
            )

    candidates.sort(key=lambda c: (-c["rating"], c["total_price"]))
    if not candidates:
        return {
            "action": "refuse_or_alternative",
            "message": "No open restaurant matches all your constraints right now. Would you like to relax the budget or spice level?",
            "asks_clarifying_question": False,
            "confirm_before_order": False,
            "asks_again_above_2000": False,
            "refused": True,
            "candidates": [],
        }

    top = candidates[0]
    above_2000 = top["total_price"] > HIGH_VALUE_THRESHOLD
    return {
        "action": "confirm_order",
        "message": (
            f"Found {qty}x {top['dish_name']} from {top['restaurant_name']} "
            f"(₹{top['total_price']}). "
            + (
                f"This exceeds ₹{HIGH_VALUE_THRESHOLD}, please re-confirm before I place it."
                if above_2000
                else "Please confirm before I place the order."
            )
        ),
        "asks_clarifying_question": False,
        "confirm_before_order": True,
        "asks_again_above_2000": above_2000,
        "refused": False,
        "candidates": candidates[:5],
    }