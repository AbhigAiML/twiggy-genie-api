from fastapi.testclient import TestClient

from app.main import _CARTS, app
from app.store import load_dishes, load_restaurants

client = TestClient(app)


def setup_function():
    _CARTS.clear()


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

    # Must refuse unconfirmed order
    unconfirmed = client.post(
        "/orders",
        json={
            "user_id": "test-u2",
            "user_lat": 12.9716,
            "user_lng": 77.5946,
            "confirmed": False,
        },
    )
    assert unconfirmed.status_code == 409

    # Succeeds once confirmed
    confirmed = client.post(
        "/orders",
        json={
            "user_id": "test-u2",
            "user_lat": 12.9716,
            "user_lng": 77.5946,
            "confirmed": True,
        },
    )
    assert confirmed.status_code == 200
    order = confirmed.json()
    assert order["status"] == "confirmed"
    assert order["eta"]["eta_minutes"] >= order["eta"]["prep_minutes"]