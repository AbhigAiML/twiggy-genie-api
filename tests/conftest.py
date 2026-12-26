import pytest
from fastapi.testclient import TestClient
from app import main
from agent.memory import MEMORY
from app import main


def _reset_stores() -> None:
    with main._STATE_LOCK:
        main._CARTS.clear()
        main._CONFIRMATIONS.clear()
        main._ORDERS.clear()
    with main._ORDER_LOCKS_GUARD:
        main._ORDER_LOCKS.clear()
    MEMORY.reset_all()

@pytest.fixture(autouse=True)
def reset_backend_state():
    for attr in ("_CARTS", "_CONFIRMATIONS", "_ORDERS"):
        store = getattr(main, attr, None)
        if isinstance(store, dict):
            store.clear()
    yield
    for attr in ("_CARTS", "_CONFIRMATIONS", "_ORDERS"):
        store = getattr(main, attr, None)
        if isinstance(store, dict):
            store.clear()


@pytest.fixture
def client():
    with TestClient(main.app) as c:
        yield c