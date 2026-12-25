from __future__ import annotations
from agent.orchestrator import AgentIntentRequest, handle_intent
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query

from app import schemas, store

app = FastAPI(
    title="Twiggy Genie Commerce API",
    version="0.1.0",
    description="Seeded commerce backend for Twiggy Genie (restaurants, menus, cart, ETA, orders).",
)

# Simple in-memory carts keyed by user_id -> {restaurant_id, items: {dish_id: qty}}
_CARTS: dict[str, dict] = {}
# High-value order safety threshold (matches intents like "asks_again_above_2000")
HIGH_VALUE_THRESHOLD = 2000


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

    if cart.subtotal > HIGH_VALUE_THRESHOLD and not payload.confirmed:
        raise HTTPException(
            status_code=409,
            detail=f"Order exceeds ₹{HIGH_VALUE_THRESHOLD}; re-confirm before placing.",
        )

    max_prep = max(item.prep_minutes for item in cart.items)
    eta = store.estimate_delivery_eta(
        restaurant_id=cart.restaurant_id,
        prep_minutes=max_prep,
        user_lat=payload.user_lat,
        user_lng=payload.user_lng,
    )

    _CARTS.pop(payload.user_id, None)
    return schemas.OrderResponse(
        order_id=f"ORD-{uuid4().hex[:8].upper()}",
        user_id=payload.user_id,
        restaurant_id=cart.restaurant_id,
        items=cart.items,
        subtotal=cart.subtotal,
        eta=schemas.ETAResponse.model_validate(eta),
        status="confirmed",
    )
@app.post("/agent/handle")
def agent_handle(payload: AgentIntentRequest) -> dict:
    return handle_intent(payload.model_dump())