from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient

from agent.memory import MEMORY
from app import main, store


def _find_dish_and_qty_above(threshold: int) -> tuple[str, str, int]:
    for rest in store.load_restaurants().values():
        if not rest.get("is_open", False):
            continue
        for dish in store.get_menu(rest["id"]) or []:
            price = int(dish["price"])
            if price > 0:
                qty = (threshold // price) + 1
                if price * qty > threshold:
                    return rest["id"], dish["id"], qty
    raise RuntimeError("No open restaurant dish found to exceed threshold")


def _reset_all() -> None:
    with main._STATE_LOCK:
        main._CARTS.clear()
        main._CONFIRMATIONS.clear()
        main._ORDERS.clear()
    with main._ORDER_LOCKS_GUARD:
        main._ORDER_LOCKS.clear()
    MEMORY.reset_all()


def test_high_value_order_requires_reconfirmation(client: TestClient):
    _reset_all()
    try:
        user_id = "high-val-user"
        rest_id, dish_id, qty = _find_dish_and_qty_above(main.HIGH_VALUE_THRESHOLD)

        add_res = client.post(
            "/cart/items",
            json={"user_id": user_id, "restaurant_id": rest_id, "dish_id": dish_id, "quantity": qty},
        )
        assert add_res.status_code in (200, 201)

        preview = client.post(
            "/orders/preview",
            json={"user_id": user_id, "user_lat": 12.9716, "user_lng": 77.5946},
        )
        assert preview.status_code == 200
        data = preview.json()
        assert data["requires_reconfirmation"] is True
        cfm_id = data["confirmation_id"]

        # Without reconfirmed_high_value=True -> 409, and token must remain unused
        rejected = client.post(
            "/orders",
            json={
                "user_id": user_id,
                "user_lat": 12.9716,
                "user_lng": 77.5946,
                "confirmation_id": cfm_id,
                "confirmed": True,
                "reconfirmed_high_value": False,
            },
        )
        assert rejected.status_code == 409
        assert "exceeds" in rejected.json()["detail"].lower()

        # Re-submitting the SAME token with reconfirmed_high_value=True -> 200
        accepted = client.post(
            "/orders",
            json={
                "user_id": user_id,
                "user_lat": 12.9716,
                "user_lng": 77.5946,
                "confirmation_id": cfm_id,
                "confirmed": True,
                "reconfirmed_high_value": True,
            },
        )
        assert accepted.status_code in (200, 201)
    finally:
        _reset_all()


def test_cart_hash_drift_rejected_409(client: TestClient):
    _reset_all()
    try:
        user_id = "drift-user"
        client.post(
            "/cart/items",
            json={"user_id": user_id, "restaurant_id": "R001", "dish_id": "D0001", "quantity": 1},
        )
        preview = client.post(
            "/orders/preview",
            json={"user_id": user_id, "user_lat": 12.9716, "user_lng": 77.5946},
        )
        assert preview.status_code == 200
        cfm_id = preview.json()["confirmation_id"]

        # Mutate cart after preview
        client.post(
            "/cart/items",
            json={"user_id": user_id, "restaurant_id": "R001", "dish_id": "D0001", "quantity": 1},
        )

        res = client.post(
            "/orders",
            json={
                "user_id": user_id,
                "user_lat": 12.9716,
                "user_lng": 77.5946,
                "confirmation_id": cfm_id,
                "confirmed": True,
                "reconfirmed_high_value": True,
            },
        )
        assert res.status_code == 409
        assert "changed after preview" in res.json()["detail"].lower()
    finally:
        _reset_all()


def test_concurrent_double_submit_only_one_wins(client: TestClient):
    _reset_all()
    try:
        user_id = "race-user"
        client.post(
            "/cart/items",
            json={"user_id": user_id, "restaurant_id": "R001", "dish_id": "D0001", "quantity": 1},
        )
        preview = client.post(
            "/orders/preview",
            json={"user_id": user_id, "user_lat": 12.9716, "user_lng": 77.5946},
        )
        assert preview.status_code == 200
        cfm_id = preview.json()["confirmation_id"]

        payload = {
            "user_id": user_id,
            "user_lat": 12.9716,
            "user_lng": 77.5946,
            "confirmation_id": cfm_id,
            "confirmed": True,
            "reconfirmed_high_value": True,
        }

        def submit(_: int) -> int:
            return client.post("/orders", json=payload).status_code

        with ThreadPoolExecutor(max_workers=10) as pool:
            statuses = list(pool.map(submit, range(10)))

        assert statuses.count(200) == 1
        assert statuses.count(409) == 9
    finally:
        _reset_all()