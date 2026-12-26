from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
import os
from pathlib import Path

DEFAULT_MEMORY_PATH = Path(
    os.getenv("TWIGGY_MEMORY_PATH", "data/memory_store.json")
)

@dataclass
class UserMemory:
    user_id: str = "default"
    city: str | None = None
    default_lat: float | None = None
    default_lng: float | None = None
    veg_type: str | None = None
    jain_friendly: bool | None = None
    max_spice: int | None = None
    max_price: int | None = None
    exclude_allergens: list[str] = field(default_factory=list)
    preferred_restaurant_id: str | None = None
    recent_order_ids: list[str] = field(default_factory=list)
    last_confirmation_id: str | None = None
    notes: dict[str, Any] = field(default_factory=dict)


class MemoryStore:
    def __init__(self, persist_path: Path | None = None) -> None:
        self._lock = threading.RLock()
        self._users: dict[str, UserMemory] = {}
        self._persist_path = persist_path
        if persist_path and persist_path.exists():
            self._load_from_disk()

    def get(self, user_id: str) -> UserMemory:
        with self._lock:
            mem = self._users.get(user_id)
            if mem is None:
                mem = UserMemory(user_id=user_id)
                self._users[user_id] = mem
            return mem

    def update_preferences(self, user_id: str, **patch: Any) -> UserMemory:
        allowed = {
            "city",
            "default_lat",
            "default_lng",
            "veg_type",
            "jain_friendly",
            "max_spice",
            "max_price",
            "preferred_restaurant_id",
        }
        with self._lock:
            mem = self.get(user_id)
            for k, v in patch.items():
                if k in allowed and v is not None:
                    setattr(mem, k, v)
            if "exclude_allergens" in patch and patch["exclude_allergens"] is not None:
                merged = {a.strip().lower() for a in mem.exclude_allergens}
                merged.update(a.strip().lower() for a in patch["exclude_allergens"])
                mem.exclude_allergens = sorted(merged)
            self._save_to_disk_locked()
            return mem

    def record_confirmation(self, user_id: str, confirmation_id: str) -> None:
        with self._lock:
            mem = self.get(user_id)
            mem.last_confirmation_id = confirmation_id
            self._save_to_disk_locked()

    def record_order(self, user_id: str, order_id: str, restaurant_id: str | None = None) -> None:
        with self._lock:
            mem = self.get(user_id)
            if order_id not in mem.recent_order_ids:
                mem.recent_order_ids.append(order_id)
                mem.recent_order_ids = mem.recent_order_ids[-10:]
            if restaurant_id:
                mem.preferred_restaurant_id = restaurant_id
            self._save_to_disk_locked()

    def clear_user(self, user_id: str) -> None:
        with self._lock:
            self._users.pop(user_id, None)
            self._save_to_disk_locked()

    def reset_all(self) -> None:
        with self._lock:
            self._users.clear()
            self._save_to_disk_locked()

    def dump(self, user_id: str) -> dict[str, Any]:
        with self._lock:
            return asdict(self.get(user_id))

    def _save_to_disk_locked(self) -> None:
        if not self._persist_path:
            return
        self._persist_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {uid: asdict(m) for uid, m in self._users.items()}
        self._persist_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _load_from_disk(self) -> None:
        raw = json.loads(self._persist_path.read_text(encoding="utf-8"))
        for uid, data in raw.items():
            self._users[uid] = UserMemory(**data)


MEMORY = MemoryStore(persist_path=DEFAULT_MEMORY_PATH)