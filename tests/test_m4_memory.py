from fastapi.testclient import TestClient

from agent.memory import MEMORY
from agent.orchestrator import handle_intent


def test_memory_defaults_and_explicit_override():
    MEMORY.reset_all()
    try:
        handle_intent(
            {
                "intent": "set_preferences",
                "user_id": "mcp-smoke-01",
                "veg_type": "veg",
                "max_spice": 2,
                "exclude_allergens": ["peanuts"],
            }
        )

        mem = MEMORY.get("mcp-smoke-01")
        assert mem.veg_type == "veg"
        assert mem.max_spice == 2
        assert mem.exclude_allergens == ["peanuts"]

        turn2 = handle_intent(
            {
                "intent": "search_menu",
                "user_id": "mcp-smoke-01",
                "text": "show me veg paneer",
            }
        )
        assert turn2["memory_context"]["memory_hit"] is True
        assert all(c["veg_type"] == "veg" for c in turn2["candidates"])

        # Explicit turn override must not mutate stored preference.
        turn3 = handle_intent(
            {
                "intent": "search_menu",
                "user_id": "mcp-smoke-01",
                "text": "spicy biryani",
                "profile": {"max_spice": 5},
            }
        )
        assert turn3["memory_context"]["user_id"] == "mcp-smoke-01"
        assert MEMORY.get("mcp-smoke-01").max_spice == 2
    finally:
        MEMORY.reset_all()


def test_memory_isolated_across_users():
    MEMORY.reset_all()
    try:
        MEMORY.update_preferences("user-a", city="Bengaluru", veg_type="veg")
        assert MEMORY.get("user-b").city is None
        assert MEMORY.get("user-b").veg_type is None
        assert MEMORY.get("default").city is None
    finally:
        MEMORY.reset_all()


def test_order_flow_records_confirmation_and_order_in_memory(client: TestClient):
    MEMORY.reset_all()
    try:
        user_id = "mcp-smoke-01"
        add_res = client.post(
            "/cart/items",
            json={
                "user_id": user_id,
                "restaurant_id": "R001",
                "dish_id": "D0001",
                "quantity": 1,
            },
        )
        assert add_res.status_code in (200, 201)

        preview = client.post(
            "/orders/preview",
            json={"user_id": user_id, "user_lat": 12.9716, "user_lng": 77.5946},
        )
        assert preview.status_code == 200
        cfm_id = preview.json()["confirmation_id"]
        assert MEMORY.get(user_id).last_confirmation_id == cfm_id

        placed = client.post(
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
        assert placed.status_code in (200, 201)
        order_id = placed.json()["order_id"]
        assert order_id in MEMORY.get(user_id).recent_order_ids
    finally:
        MEMORY.reset_all()