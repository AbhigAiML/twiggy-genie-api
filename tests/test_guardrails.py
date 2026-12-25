from fastapi.testclient import TestClient

from app.main import _CARTS, _CONFIRMATIONS, _ORDERS, app
from app.store import load_dishes, load_restaurants

client = TestClient(app)


def setup_function():
    _CARTS.clear()
    _CONFIRMATIONS.clear()
    _ORDERS.clear()


def test_health_and_seed_ids():
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["restaurants"] == 120
    assert body["dishes"] == 3000
    assert body["intents"] == 40
    assert "R001" in load_restaurants()
    assert "D0001" in load_dishes()


def test_get_menu_and_filters():
    resp = client.get(
        "/restaurants/R001/menu",
        params={"veg_type": "veg", "exclude_allergens": ["peanut"]},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["restaurant"]["id"] == "R001"
    for dish in data["dishes"]:
        assert dish["veg_type"] == "veg"
        assert "peanut" not in [a.lower() for a in dish["allergens"]]


def test_closed_restaurant_blocks_cart():
    closed = next(
        (r for r in load_restaurants().values() if not r.get("is_open", False)),
        None,
    )
    if closed is None:
        return
    menu = client.get(f"/restaurants/{closed['id']}/menu").json()["dishes"]
    resp = client.post(
        "/cart/items",
        json={
            "user_id": "test-u1",
            "restaurant_id": closed["id"],
            "dish_id": menu[0]["id"],
            "quantity": 1,
        },
    )
    assert resp.status_code == 400
    assert "closed" in resp.json()["detail"].lower()


def test_cart_and_order_confirmation_flow():
    add = client.post(
        "/cart/items",
        json={
            "user_id": "test-u2",
            "restaurant_id": "R001",
            "dish_id": "D0001",
            "quantity": 1,
        },
    )
    assert add.status_code == 200
    assert add.json()["total_items"] == 1

    # 1. Generate preview + confirmation token
    preview = client.post(
        "/orders/preview",
        json={
            "user_id": "test-u2",
            "user_lat": 12.9716,
            "user_lng": 77.5946,
        },
    )
    assert preview.status_code == 200
    preview_body = preview.json()
    cfm_id = preview_body["confirmation_id"]

    # 2. Must refuse unconfirmed order
    unconfirmed = client.post(
        "/orders",
        json={
            "user_id": "test-u2",
            "user_lat": 12.9716,
            "user_lng": 77.5946,
            "confirmation_id": cfm_id,
            "confirmed": False,
        },
    )
    assert unconfirmed.status_code == 409

    # 3. If subtotal > ₹2000, must refuse without reconfirmed_high_value
    if preview_body["requires_reconfirmation"]:
        missing_reconfirm = client.post(
            "/orders",
            json={
                "user_id": "test-u2",
                "user_lat": 12.9716,
                "user_lng": 77.5946,
                "confirmation_id": cfm_id,
                "confirmed": True,
                "reconfirmed_high_value": False,
            },
        )
        assert missing_reconfirm.status_code == 409

    # 4. Succeeds once confirmed (and reconfirmed if above threshold)
    confirmed = client.post(
        "/orders",
        json={
            "user_id": "test-u2",
            "user_lat": 12.9716,
            "user_lng": 77.5946,
            "confirmation_id": cfm_id,
            "confirmed": True,
            "reconfirmed_high_value": True,
        },
    )
    assert confirmed.status_code == 200
    order = confirmed.json()
    assert order["status"] == "PLACED"
    assert order["status_history"] == ["PLACED"]
    assert order["eta"]["eta_minutes"] >= order["eta"]["prep_minutes"]