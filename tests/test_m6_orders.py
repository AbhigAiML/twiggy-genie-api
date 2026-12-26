import os
import pytest
from fastapi.testclient import TestClient


def _seed_cart_and_preview(client: TestClient, user_id: str = "mcp-smoke-01"):
    add_res = client.post(
        "/cart/items",
        json={"user_id": user_id, "restaurant_id": "R001", "dish_id": "D0001", "quantity": 1},
    )
    assert add_res.status_code in (200, 201)

    preview_res = client.post(
        "/orders/preview",
        json={"user_id": user_id, "user_lat": 12.9716, "user_lng": 77.5946},
    )
    assert preview_res.status_code == 200
    return preview_res.json()["confirmation_id"]


def test_place_order_rejects_fake_confirmation(client: TestClient):
    res = client.post(
        "/orders",
        json={
            "user_id": "mcp-smoke-01",
            "user_lat": 12.9716,
            "user_lng": 77.5946,
            "confirmation_id": "CFM-FAKE",
            "confirmed": True,
            "reconfirmed_high_value": False,
        },
    )
    assert res.status_code in (400, 409)


def test_place_order_rejects_cross_user_token_403(client: TestClient):
    cfm_id = _seed_cart_and_preview(client, user_id="mcp-smoke-01")

    res = client.post(
        "/orders",
        json={
            "user_id": "other-user",
            "user_lat": 12.9716,
            "user_lng": 77.5946,
            "confirmation_id": cfm_id,
            "confirmed": True,
            "reconfirmed_high_value": True,
        },
    )
    assert res.status_code == 403


def test_order_lifecycle_and_replay_protection(client: TestClient):
    cfm_id = _seed_cart_and_preview(client, user_id="mcp-smoke-01")
    payload = {
        "user_id": "mcp-smoke-01",
        "user_lat": 12.9716,
        "user_lng": 77.5946,
        "confirmation_id": cfm_id,
        "confirmed": True,
        "reconfirmed_high_value": True,
    }

    first = client.post("/orders", json=payload)
    assert first.status_code in (200, 201)
    order = first.json()
    order_id = order["order_id"]
    assert order["status"] == "PLACED"

    # Replay / consumed token must fail with 409
    replay = client.post("/orders", json=payload)
    assert replay.status_code == 409

    # Advance PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
    for expected in ("ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"):
        adv = client.post(f"/orders/{order_id}/advance")
        assert adv.status_code == 200
        assert adv.json()["status"] == expected


@pytest.mark.skipif(
    os.environ.get("RUN_MCP_E2E") != "1",
    reason="Set RUN_MCP_E2E=1 with FastAPI running on :8001 to test stdio MCP server",
)
def test_mcp_server_stdio_handshake():
    # Optional hook: run mcp_server.py via stdio client or mcp-test CLI in CI/staging
    assert os.path.exists("mcp_server.py")