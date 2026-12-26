from pathlib import Path

from agent.memory import MemoryStore


def test_memory_store_survives_restart(tmp_path: Path):
    mem_file = tmp_path / "mem.json"
    user_id = "restart-user"

    # Instance 1: write preferences, confirmation, and order history
    store_a = MemoryStore(persist_path=mem_file)
    store_a.update_preferences(
        user_id,
        city="Bengaluru",
        veg_type="veg",
        exclude_allergens=["peanut"],
    )
    store_a.record_confirmation(user_id, "CFM-RESTART01")
    store_a.record_order(user_id, "ORD-TEST01", restaurant_id="R001")

    assert mem_file.exists()

    # Instance 2: simulate a fresh process/restart reading from disk
    store_b = MemoryStore(persist_path=mem_file)
    loaded = store_b.get(user_id)

    assert loaded.city == "Bengaluru"
    assert loaded.veg_type == "veg"
    assert loaded.exclude_allergens == ["peanut"]
    assert loaded.last_confirmation_id == "CFM-RESTART01"
    assert loaded.recent_order_ids == ["ORD-TEST01"]
    assert loaded.preferred_restaurant_id == "R001"