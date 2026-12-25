from __future__ import annotations

import hashlib
import time
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query

from agent.orchestrator import AgentIntentRequest, handle_intent
from app import schemas, store

app = FastAPI(
    title="Twiggy Genie Commerce API",
    version="0.1.0",
    description="Seeded commerce backend for Twiggy Genie (restaurants, menus, cart, ETA, orders).",
)

# Simple in-memory carts keyed by user_id -> {restaurant_id, items: {dish_id: qty}}
_CARTS: dict[str, dict] = {}
CONFIRMATION_TTL_SECONDS = 300  # 5 minutes
ORDER_STAGES: list[str] = [
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
]

# confirmation_id -> {user_id, cart_hash, subtotal, expires_at, used}
_CONFIRMATIONS: dict[str, dict] = {}
# order_id -> OrderResponse dict
_ORDERS: dict[str, dict] = {}

# High-value order safety threshold (matches intents like "asks_again_above_2000")
HIGH_VALUE_THRESHOLD = 2000


def _cart_hash(cart: schemas.CartResponse) -> str:
    payload = "|".join(
        f"{item.dish_id}:{item.quantity}:{item.unit_price}"
        for item in sorted(cart.items, key=lambda i: i.dish_id)
    )
    raw = f"{cart.user_id}:{cart.restaurant_id}:{payload}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _build_cart_response(user_id: str) -> schemas.CartResponse:
    cart = _CARTS.get(user_id)
    if not cart or not cart["items"]:
        return schemas.CartResponse(
            user_id=user_id,
            restaurant_id=None,
            items=[],
            subtotal=0,
            total_items=0,
        )

    items: list[schemas.CartItem] = []
    subtotal = 0
    total_items = 0
    restaurant_id = cart["restaurant_id"]

    for dish_id, qty in cart["items"].items():
        dish = store.get_dish(dish_id)
        if dish is None:
            continue
        line_total = int(dish["price"]) * qty
        subtotal += line_total
        total_items += qty
        items.append(
            schemas.CartItem(
                restaurant_id=restaurant_id,
                dish_id=dish_id,
                name=dish["name"],
                unit_price=int(dish["price"]),
                quantity=qty,
                line_total=line_total,
                prep_minutes=int(dish["prep_minutes"]),
                allergens=list(dish["allergens"]),
            )
        )

    return schemas.CartResponse(
        user_id=user_id,
        restaurant_id=restaurant_id,
        items=items,
        subtotal=subtotal,
        total_items=total_items,
    )


@app.get("/health")
def health() -> dict[str, int]:
    return {
        "restaurants": len(store.load_restaurants()),
        "dishes": len(store.load_dishes()),
        "intents": len(store.load_intents()),
    }


@app.get("/restaurants", response_model=list[schemas.Restaurant])
def list_restaurants(
    city: str | None = None,
    cuisine: str | None = None,
    only_open: bool = False,
    min_rating: float | None = Query(default=None, ge=0.0, le=5.0),
) -> list[dict]:
    results = list(store.load_restaurants().values())
    if city:
        needle = city.strip().lower()
        results = [r for r in results if r["city"].lower() == needle]
    if cuisine:
        needle = cuisine.strip().lower()
        results = [r for r in results if needle in r["cuisine"].lower()]
    if only_open:
        results = [r for r in results if r.get("is_open", False)]
    if min_rating is not None:
        results = [r for r in results if r["rating"] >= min_rating]
    return results


@app.get("/restaurants/{restaurant_id}", response_model=schemas.Restaurant)
def get_restaurant(restaurant_id: str) -> dict:
    restaurant = store.get_restaurant(restaurant_id)
    if restaurant is None:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    return restaurant


@app.get("/restaurants/{restaurant_id}/menu", response_model=schemas.MenuResponse)
def get_menu(
    restaurant_id: str,
    veg_type: str | None = None,
    jain_friendly: bool | None = None,
    max_spice: int | None = Query(default=None, ge=0, le=5),
    max_price: int | None = Query(default=None, ge=0),
    exclude_allergens: list[str] = Query(default=[]),
) -> schemas.MenuResponse:
    restaurant = store.get_restaurant(restaurant_id)
    if restaurant is None:
        raise HTTPException(status_code=404, detail="Restaurant not found")

    dishes = store.get_menu(restaurant_id) or []
    excluded = {a.strip().lower() for a in exclude_allergens}

    if veg_type:
        dishes = [d for d in dishes if d["veg_type"] == veg_type]
    if jain_friendly is not None:
        dishes = [d for d in dishes if d["jain_friendly"] is jain_friendly]
    if max_spice is not None:
        dishes = [d for d in dishes if d["spice_level"] <= max_spice]
    if max_price is not None:
        dishes = [d for d in dishes if d["price"] <= max_price]
    if excluded:
        dishes = [
            d
            for d in dishes
            if not (excluded & {a.lower() for a in d["allergens"]})
        ]

    return schemas.MenuResponse(
        restaurant=schemas.Restaurant.model_validate(restaurant),
        total_dishes=len(dishes),
        dishes=[schemas.Dish.model_validate(d) for d in dishes],
    )


@app.get("/restaurants/{restaurant_id}/eta", response_model=schemas.ETAResponse)
def get_eta(
    restaurant_id: str,
    prep_minutes: int = Query(ge=1),
    user_lat: float = Query(...),
    user_lng: float = Query(...),
) -> schemas.ETAResponse:
    if store.get_restaurant(restaurant_id) is None:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    eta = store.estimate_delivery_eta(
        restaurant_id=restaurant_id,
        prep_minutes=prep_minutes,
        user_lat=user_lat,
        user_lng=user_lng,
    )
    return schemas.ETAResponse.model_validate(eta)


@app.get("/cart", response_model=schemas.CartResponse)
def get_cart(user_id: str = Query(default="default")) -> schemas.CartResponse:
    return _build_cart_response(user_id)


@app.post("/cart/items", response_model=schemas.CartResponse)
def add_to_cart(payload: schemas.AddToCartRequest) -> schemas.CartResponse:
    ok, reason = store.validate_can_order(payload.restaurant_id, payload.dish_id)
    if not ok:
        status = 404 if "not found" in reason.lower() else 400
        raise HTTPException(status_code=status, detail=reason)

    cart = _CARTS.setdefault(
        payload.user_id, {"restaurant_id": payload.restaurant_id, "items": {}}
    )
    if cart["items"] and cart["restaurant_id"] != payload.restaurant_id:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Cart already contains items from '{cart['restaurant_id']}'. "
                "Clear the cart before ordering from another restaurant."
            ),
        )

    cart["restaurant_id"] = payload.restaurant_id
    cart["items"][payload.dish_id] = (
        cart["items"].get(payload.dish_id, 0) + payload.quantity
    )
    return _build_cart_response(payload.user_id)


@app.delete("/cart", response_model=schemas.CartResponse)
def clear_cart(user_id: str = Query(default="default")) -> schemas.CartResponse:
    _CARTS.pop(user_id, None)
    return _build_cart_response(user_id)


@app.post("/orders/preview", response_model=schemas.PreviewOrderResponse)
def preview_order(payload: schemas.PreviewOrderRequest) -> schemas.PreviewOrderResponse:
    cart = _build_cart_response(payload.user_id)
    if not cart.items or cart.restaurant_id is None:
        raise HTTPException(status_code=400, detail="Cart is empty.")

    if not store.is_restaurant_open(cart.restaurant_id):
        raise HTTPException(
            status_code=400,
            detail=f"Restaurant '{cart.restaurant_id}' is currently closed.",
        )

    max_prep = max(item.prep_minutes for item in cart.items)
    eta = store.estimate_delivery_eta(
        restaurant_id=cart.restaurant_id,
        prep_minutes=max_prep,
        user_lat=payload.user_lat,
        user_lng=payload.user_lng,
    )

    confirmation_id = f"CFM-{uuid4().hex[:10].upper()}"
    _CONFIRMATIONS[confirmation_id] = {
        "user_id": payload.user_id,
        "cart_hash": _cart_hash(cart),
        "subtotal": cart.subtotal,
        "expires_at": time.time() + CONFIRMATION_TTL_SECONDS,
        "used": False,
    }

    return schemas.PreviewOrderResponse(
        confirmation_id=confirmation_id,
        expires_in_seconds=CONFIRMATION_TTL_SECONDS,
        user_id=payload.user_id,
        restaurant_id=cart.restaurant_id,
        items=cart.items,
        subtotal=cart.subtotal,
        eta=schemas.ETAResponse.model_validate(eta),
        requires_reconfirmation=cart.subtotal > HIGH_VALUE_THRESHOLD,
    )


@app.post("/orders", response_model=schemas.OrderResponse)
def place_order(payload: schemas.PlaceOrderRequest) -> schemas.OrderResponse:
    cart = _build_cart_response(payload.user_id)
    if not cart.items or cart.restaurant_id is None:
        raise HTTPException(status_code=400, detail="Cart is empty.")

    if not store.is_restaurant_open(cart.restaurant_id):
        raise HTTPException(
            status_code=400,
            detail=f"Restaurant '{cart.restaurant_id}' is currently closed.",
        )

    if not payload.confirmed:
        raise HTTPException(
            status_code=409,
            detail="Order requires explicit user confirmation (confirmed=true).",
        )

    token = _CONFIRMATIONS.get(payload.confirmation_id)
    if token is None:
        raise HTTPException(status_code=409, detail="Invalid confirmation_id.")
    if token["user_id"] != payload.user_id:
        raise HTTPException(status_code=403, detail="confirmation_id belongs to another user.")
    if token["used"]:
        raise HTTPException(status_code=409, detail="confirmation_id has already been used.")
    if time.time() > token["expires_at"]:
        raise HTTPException(status_code=409, detail="confirmation_id has expired.")
    if token["cart_hash"] != _cart_hash(cart):
        raise HTTPException(
            status_code=409,
            detail="Cart changed after preview; call /orders/preview again.",
        )

    if cart.subtotal > HIGH_VALUE_THRESHOLD and not payload.reconfirmed_high_value:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Order exceeds ₹{HIGH_VALUE_THRESHOLD}; "
                "set reconfirmed_high_value=true after asking the user again."
            ),
        )

    max_prep = max(item.prep_minutes for item in cart.items)
    eta = store.estimate_delivery_eta(
        restaurant_id=cart.restaurant_id,
        prep_minutes=max_prep,
        user_lat=payload.user_lat,
        user_lng=payload.user_lng,
    )

    order_id = f"ORD-{uuid4().hex[:8].upper()}"
    order = schemas.OrderResponse(
        order_id=order_id,
        user_id=payload.user_id,
        restaurant_id=cart.restaurant_id,
        items=cart.items,
        subtotal=cart.subtotal,
        eta=schemas.ETAResponse.model_validate(eta),
        status="PLACED",
        status_history=["PLACED"],
    )

    token["used"] = True
    _ORDERS[order_id] = order.model_dump()
    _CARTS.pop(payload.user_id, None)
    return order


@app.get("/orders/{order_id}", response_model=schemas.OrderResponse)
def get_order(order_id: str) -> schemas.OrderResponse:
    order = _ORDERS.get(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return schemas.OrderResponse.model_validate(order)


@app.post("/orders/{order_id}/advance", response_model=schemas.OrderResponse)
def advance_order_status(order_id: str) -> schemas.OrderResponse:
    order = _ORDERS.get(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")

    idx = ORDER_STAGES.index(order["status"])
    if idx < len(ORDER_STAGES) - 1:
        next_status = ORDER_STAGES[idx + 1]
        order["status"] = next_status
        order["status_history"].append(next_status)

    return schemas.OrderResponse.model_validate(order)


@app.post("/agent/handle")
def agent_handle(payload: AgentIntentRequest) -> dict:
    return handle_intent(payload.model_dump())