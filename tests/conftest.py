"""Test environment setup.

Everything here runs before the backend is imported anywhere, because the
engine, the storage backend and the settings object are all built at import
time from environment variables.

Three things are isolated:

* **The database.** Tests get their own SQLite file. Previously they ran
  against whatever DATABASE_URL pointed at, which meant `pytest` quietly mixed
  test orders and refunds into the development database.
* **Storage.** Evidence photographs are written under tests/.storage instead of
  the real storage tree.
* **The LLM.** GROQ_API_KEY is cleared so no test can reach the network or
  spend credits; the orchestrator falls back to deterministic routing, which is
  what the assertions expect.
"""
import io
import os
import shutil
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT_DIR = Path(__file__).resolve().parents[1]
TEST_DB = ROOT_DIR / "tests" / ".test_foodguard.db"
TEST_STORAGE = ROOT_DIR / "tests" / ".storage"

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB}"
os.environ["GROQ_API_KEY"] = ""
# The suite logs in dozens of times from one address. With limits on it would
# fail at the 6th login on the limit rather than on anything it is testing.
# Rate limiting is verified separately, by asking for it explicitly.
# Deliberately NOT "RATELIMIT_ENABLED": slowapi reads that exact name from the
# environment itself, as a raw string, and a non-empty string is truthy -- so
# setting it to "false" leaves limits ON. See backend/core/ratelimit.py.
os.environ["FOODGUARD_RATELIMIT_ENABLED"] = "false"
os.environ.setdefault("SECRET_KEY", "test-secret-key-at-least-32-characters-long-ok")
os.environ["STORAGE_DIR"] = str(TEST_STORAGE)
os.environ["EVIDENCE_DIR"] = str(TEST_STORAGE / "evidence")
os.environ["MENU_IMAGES_DIR"] = str(TEST_STORAGE / "menu")
os.environ["RESTAURANT_IMAGES_DIR"] = str(TEST_STORAGE / "restaurants")


def _clean_slate() -> None:
    """Delete last run's database and storage.

    This has to happen at import time, not in a fixture. `backend/main.py`
    calls `Base.metadata.create_all()` when it is imported, and the test
    modules import it at module level -- so pytest's *collection* phase already
    creates the file and opens a pooled connection. Unlinking it after that
    leaves the connection pointing at a deleted inode, and SQLite then reports
    every write as "attempt to write a readonly database".

    conftest.py is imported before any test module, so deleting here is safe.
    """
    try:
        if TEST_DB.exists():
            TEST_DB.unlink()
        for suffix in ("-wal", "-shm"):
            sidecar = TEST_DB.with_name(TEST_DB.name + suffix)
            if sidecar.exists():
                sidecar.unlink()
    except OSError:
        pass

    if TEST_STORAGE.exists():
        shutil.rmtree(TEST_STORAGE, ignore_errors=True)
    TEST_STORAGE.mkdir(parents=True, exist_ok=True)
    (TEST_STORAGE / "evidence").mkdir(exist_ok=True)
    (TEST_STORAGE / "menu").mkdir(exist_ok=True)
    (TEST_STORAGE / "restaurants").mkdir(exist_ok=True)


_clean_slate()


def _create_schema() -> None:
    """Build the test schema straight from the models.

    Tests deliberately do **not** run Alembic migrations. Two reasons: a
    throwaway database wants the current models, not a replay of their history,
    and migrating 20-odd tables on every run would cost more than the whole
    suite currently takes.

    This used to happen by accident. `backend/main.py` called
    `Base.metadata.create_all()` at import time, and the test modules import it
    at module level, so pytest's collection phase created the schema as a side
    effect. That call has been removed -- the schema is now Alembic's
    responsibility in production -- so the tests have to ask for it. Without
    this, collection fails on the first query with "no such table".
    """
    from backend.database.session import Base, engine
    import backend.models.entities  # noqa: F401  (registers the tables)

    Base.metadata.create_all(bind=engine)


_create_schema()


# ---------------------------------------------------------------------------
# Images
#
# A flat colour has zero edge variance, so the quality gate reads it as blur
# and refuses it -- correctly. Tests that need an acceptable photograph must
# use something with real detail.
# ---------------------------------------------------------------------------

def photo_bytes(size: int = 640, seed: int = 0) -> bytes:
    """A photograph that passes the quality gate."""
    rng = np.random.default_rng(seed)
    array = rng.integers(40, 215, size=(size, size, 3), dtype=np.uint8)
    buffer = io.BytesIO()
    Image.fromarray(array).save(buffer, format="JPEG", quality=92)
    return buffer.getvalue()


def blurry_bytes(size: int = 640) -> bytes:
    """A flat image: no edges at all, so it reads as blur."""
    buffer = io.BytesIO()
    Image.new("RGB", (size, size), (130, 110, 90)).save(buffer, format="JPEG", quality=92)
    return buffer.getvalue()


def black_bytes(size: int = 640) -> bytes:
    """What a camera produces when the stream never attached."""
    buffer = io.BytesIO()
    Image.new("RGB", (size, size), (0, 0, 0)).save(buffer, format="JPEG", quality=92)
    return buffer.getvalue()


@pytest.fixture(scope="session", autouse=True)
def database():
    """Seed the database once for the whole run.

    The file itself was already cleared at import time by _clean_slate(); all
    this does is make sure the schema exists and fill it. Nothing is deleted
    here, because connections are open by now.
    """
    import sys
    if str(ROOT_DIR) not in sys.path:
        sys.path.insert(0, str(ROOT_DIR))

    from backend.database.session import Base, engine
    Base.metadata.create_all(bind=engine)

    from scripts.seed_data import seed
    seed(deterministic=True)

    # Disable the cross-order velocity cap for the suite.
    #
    # The whole suite acts as one seeded customer and files far more than three
    # complaints across a run, so the cap -- working exactly as designed --
    # would block most of them. The same situation as the rate limiter, and
    # handled the same way: switched off here, and switched back on by the one
    # module that actually tests it (tests/test_velocity_and_settings.py, via
    # temp_setting), so the control is exercised rather than merely configured.
    #
    # 0 is the documented disable value, so this uses the real mechanism rather
    # than a test-only back door.
    from backend.database.session import SessionLocal
    from backend.services import settings_service

    session = SessionLocal()
    try:
        settings_service.set_setting(session, settings_service.COMPLAINT_VELOCITY_CAP, 0)
        session.commit()
    finally:
        session.close()

    yield

    # Close the pool before touching the file, or the next run inherits a
    # half-open handle.
    from backend.database.session import engine as live_engine
    live_engine.dispose()


@pytest.fixture
def db_session():
    from backend.database.session import SessionLocal
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from backend.main import app
    return TestClient(app)


def login(client, email: str, password: str) -> dict:
    """Authorisation header for a seeded account."""
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


CUSTOMER = ("customer1@foodguard.local", "CustomerOnePass!2026")
RESTAURANT = ("olive@foodguard.local", "OliveKitchenPass!2026")
DELIVERY = ("delivery1@foodguard.local", "DeliveryPass!2026_1111")
ADMIN = ("admin@foodguard.local", "AdminSecurePass!2026")


def build_delivered_order(seed: int = 11) -> dict:
    """Take one order all the way to DELIVERED, with real evidence photos.

    `seed` varies the photographs: evidence is deduplicated by hash, so two
    orders built with identical images would collide.
    """
    from fastapi.testclient import TestClient

    from backend.main import app

    api = TestClient(app)
    customer = login(api, *CUSTOMER)
    restaurant = login(api, *RESTAURANT)
    courier = login(api, *DELIVERY)

    listing = api.get("/api/customer/restaurants", headers=customer).json()
    detail = api.get(f"/api/customer/restaurants/{listing[0]['id']}", headers=customer).json()
    menu = detail["menu_items"][:2]

    created = api.post("/api/customer/orders", headers=customer, json={
        "restaurant_id": detail["id"],
        "items": [{"menu_item_id": item["id"], "quantity": 2} for item in menu],
        "delivery_address": "Flat 402, Sunshine Heights, Bandra West",
    })
    assert created.status_code == 200, created.text
    order = created.json()
    order_id = order["id"]

    for status in ("RESTAURANT_ACCEPTED", "PREPARING"):
        api.post(f"/api/restaurant/orders/{order_id}/status",
                 headers=restaurant, json={"status": status})

    api.post(f"/api/restaurant/orders/{order_id}/dispatch-evidence", headers=restaurant,
             files={"photo": ("dispatch.jpg", photo_bytes(seed=seed), "image/jpeg")})
    api.post(f"/api/restaurant/orders/{order_id}/status",
             headers=restaurant, json={"status": "READY_FOR_DISPATCH"})

    api.post(f"/api/delivery/orders/{order_id}/accept", headers=courier)
    for status in ("PICKED_UP", "OUT_FOR_DELIVERY"):
        api.post(f"/api/delivery/orders/{order_id}/status",
                 headers=courier, json={"status": status})

    api.post(f"/api/delivery/orders/{order_id}/delivery-evidence", headers=courier,
             files={"photo": ("delivered.jpg", photo_bytes(seed=seed + 1), "image/jpeg")})
    delivered = api.post(f"/api/delivery/orders/{order_id}/status",
                         headers=courier, json={"status": "DELIVERED"})
    assert delivered.status_code == 200, delivered.text

    return order


@pytest.fixture(scope="session")
def delivered_order(database):
    """One delivered order, shared by tests that only need to read one."""
    return build_delivered_order(seed=11)


@pytest.fixture(scope="session")
def fresh_delivered_order(database):
    """A factory for tests that need an order each.

    Only one complaint can be open per order, and a fully refunded order
    accepts no more, so a test filing several complaints needs several orders.
    """
    counter = {"seed": 40}

    def _make() -> dict:
        counter["seed"] += 2
        return build_delivered_order(seed=counter["seed"])

    return _make


@pytest.fixture(scope="session")
def sample_complaint(delivered_order):
    """A complaint with a decision, written directly.

    Inserted through the ORM rather than through the pipeline: the tests that
    use this are about the admin views, not about inference, and running YOLO
    and DINOv2 to produce a row they only list would make the suite slow for
    no added coverage.
    """
    from datetime import datetime
    from decimal import Decimal

    from backend.database.session import SessionLocal
    from backend.models.entities import Complaint, ComplaintDecision
    from backend.models.enums import ComplaintStatus, DecisionStatus

    session = SessionLocal()
    try:
        complaint = Complaint(
            complaint_number=f"CMP-TEST-{datetime.utcnow().strftime('%H%M%S')}",
            order_id=delivered_order["id"],
            customer_id=(
                session.query(Complaint).first().customer_id
                if session.query(Complaint).first()
                else None
            ),
            category="FOOD_SPILLAGE",
            description="Seeded for admin view tests.",
            status=ComplaintStatus.REJECTED.value,
            attempt_count=1,
        )
        if complaint.customer_id is None:
            from backend.models.entities import CustomerProfile, User
            user = session.query(User).filter(User.email == CUSTOMER[0]).first()
            complaint.customer_id = session.query(CustomerProfile).filter(
                CustomerProfile.user_id == user.id
            ).first().id

        session.add(complaint)
        session.flush()

        session.add(ComplaintDecision(
            complaint_id=complaint.id,
            decision=DecisionStatus.REJECTED.value,
            recommended_refund_amount=Decimal("0.00"),
            confidence_score=Decimal("0.9000"),
            explanation="Containers appeared intact in the submitted photo.",
            is_automated=True,
        ))
        session.commit()
        return {"id": complaint.id, "complaint_number": complaint.complaint_number}
    finally:
        session.close()
