from __future__ import annotations

import os
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer

mcp = MCPServer("twiggy-genie")

BASE_URL = os.getenv("TWIGGY_API_URL", "http://127.0.0.1:8001").rstrip("/")
DEFAULT_USER_ID = os.getenv("TWIGGY_DEFAULT_USER_ID", "default")
AUTH_TOKEN = os.getenv("TWIGGY_AUTH_TOKEN", "")

mcp = MCPServer("twiggy-genie")


def _headers(user_id: str | None = None) -> dict[str, str]:
    headers: dict[str, str] = {"X-User-Id": user_id or DEFAULT_USER_ID}
    if AUTH_TOKEN:
        headers["Authorization"] = f"Bearer {AUTH_TOKEN}"
    return headers


def _request(
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json: dict[str, Any] | None = None,
    user_id: str | None = None,
) -> dict[str, Any] | list[Any]:
    cleaned_params = {k: v for k, v in (params or {}).items() if v is not None}
    with httpx.Client(base_url=BASE_URL, timeout=15.0) as client:
        resp = client.request(
            method,
            path,
            params=cleaned_params,
            json=json,
            headers=_headers(user_id),
        )
    if resp.is_error:
        try:
            detail = resp.json()
        except ValueError:
            detail = resp.text
        raise RuntimeError(f"Twiggy API error ({resp.status_code}) on {method} {path}: {detail}")
    return resp.json()


@mcp.tool()
def health_check() -> dict[str, Any]:
    """Return counts of loaded restaurants, dishes, and eval intents."""
    return _request("GET", "/health")  # type: ignore[return-value]


@mcp.tool()
def search_restaurants(
    city: str | None = None,
    cuisine: str | None = None,
    only_open: bool = False,
    min_rating: float | None = None,
) -> list[dict[str, Any]]:
    """Search restaurants with optional city, cuisine, open-status, and rating filters."""
    return _request(  # type: ignore[return-value]
        "GET",
        "/restaurants",
        params={
            "city": city,
            "cuisine": cuisine,
            "only_open": only_open,
            "min_rating": min_rating,
        },
    )


@mcp.tool()
def get_restaurant(restaurant_id: str) -> dict[str, Any]:
    """Fetch details for a single restaurant by ID."""
    return _request("GET", f"/restaurants/{restaurant_id}")  # type: ignore[return-value]


@mcp.tool()
def get_menu(
    restaurant_id: str,
    veg_type: str | None = None,
    jain_friendly: bool | None = None,
    max_spice: int | None = None,
    max_price: int | None = None,
    exclude_allergens: list[str] | None = None,
) -> dict[str, Any]:
    """Get a restaurant's menu with optional diet, spice, price, and allergen filters."""
    return _request(  # type: ignore[return-value]
        "GET",
        f"/restaurants/{restaurant_id}/menu",
        params={
            "veg_type": veg_type,
            "jain_friendly": jain_friendly,
            "max_spice": max_spice,
            "max_price": max_price,
            "exclude_allergens": exclude_allergens or [],
        },
    )


@mcp.tool()
def get_eta(
    restaurant_id: str,
    prep_minutes: int,
    user_lat: float,
    user_lng: float,
) -> dict[str, Any]:
    """Estimate delivery ETA using prep time plus Haversine distance from the user."""
    return _request(  # type: ignore[return-value]
        "GET",
        f"/restaurants/{restaurant_id}/eta",
        params={
            "prep_minutes": prep_minutes,
            "user_lat": user_lat,
            "user_lng": user_lng,
        },
    )


@mcp.tool()
def get_cart(user_id: str = DEFAULT_USER_ID) -> dict[str, Any]:
    """Fetch the current cart for a user."""
    return _request("GET", "/cart", params={"user_id": user_id}, user_id=user_id)  # type: ignore[return-value]


@mcp.tool()
def add_to_cart(
    restaurant_id: str,
    dish_id: str,
    quantity: int = 1,
    user_id: str = DEFAULT_USER_ID,
) -> dict[str, Any]:
    """Add a dish to the user's cart (blocks closed restaurants and mixed-restaurant carts)."""
    return _request(  # type: ignore[return-value]
        "POST",
        "/cart/items",
        json={
            "user_id": user_id,
            "restaurant_id": restaurant_id,
            "dish_id": dish_id,
            "quantity": quantity,
        },
        user_id=user_id,
    )


@mcp.tool()
def clear_cart(user_id: str = DEFAULT_USER_ID) -> dict[str, Any]:
    """Clear all items from the user's cart."""
    return _request("DELETE", "/cart", params={"user_id": user_id}, user_id=user_id)  # type: ignore[return-value]


@mcp.tool()
def preview_order(
    user_lat: float,
    user_lng: float,
    user_id: str = DEFAULT_USER_ID,
) -> dict[str, Any]:
    """Preview the cart, compute ETA, and issue a short-lived confirmation_id."""
    return _request(  # type: ignore[return-value]
        "POST",
        "/orders/preview",
        json={
            "user_id": user_id,
            "user_lat": user_lat,
            "user_lng": user_lng,
        },
        user_id=user_id,
    )


@mcp.tool()
def place_order(
    confirmation_id: str,
    user_lat: float,
    user_lng: float,
    confirmed: bool = True,
    reconfirmed_high_value: bool = False,
    user_id: str = DEFAULT_USER_ID,
) -> dict[str, Any]:
    """Place an order using a valid, unexpired confirmation_id from preview_order."""
    return _request(  # type: ignore[return-value]
        "POST",
        "/orders",
        json={
            "user_id": user_id,
            "user_lat": user_lat,
            "user_lng": user_lng,
            "confirmation_id": confirmation_id,
            "confirmed": confirmed,
            "reconfirmed_high_value": reconfirmed_high_value,
        },
        user_id=user_id,
    )


@mcp.tool()
def get_order(order_id: str) -> dict[str, Any]:
    """Get current status and history for an order."""
    return _request("GET", f"/orders/{order_id}")  # type: ignore[return-value]


@mcp.tool()
def advance_order(order_id: str) -> dict[str, Any]:
    """Advance an order one stage through PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED."""
    return _request("POST", f"/orders/{order_id}/advance")  # type: ignore[return-value]


if __name__ == "__main__":
    mcp.run(transport="stdio")