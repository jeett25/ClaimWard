"""The 24-hour demonstration refresh.

This deletes data, so the tests are mostly about the boundary: that it empties
everything transactional, and that it does not touch the handful of things the
demonstration needs in order to still work afterwards.

The preserve list is the dangerous part. If an account or a restaurant row went
with the orders, one-click entry would break and nobody would notice until a
visitor hit it.

Everything here runs against its OWN database and its own evidence directory.
The suite's database is seeded once for the whole session and shared, so a test
that empties it destroys fixtures other modules are still holding IDs from.
pytest-randomly means ordering cannot be relied on to hide that, which is
exactly the right outcome: the isolation has to be real.
"""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from backend.models.entities import (
    Base,
    CustomerProfile,
    DeliveryPartnerProfile,
    MenuItem,
    MenuItemDetectionMapping,
    Restaurant,
    User,
    INITIAL_TRUST_SCORE,
)
from backend.models.enums import UserRole
from backend.core.config import settings
from backend.services import demo_refresh, settings_service
from backend.services.demo_catalog import RESTAURANT_CONFIGS


@pytest.fixture
def db_session(tmp_path, monkeypatch):
    """A database of this module's own, plus an evidence tree of its own."""
    engine = create_engine(f"sqlite:///{tmp_path / 'refresh.db'}")
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False)
    session = Session()

    evidence = tmp_path / "evidence"
    evidence.mkdir()
    monkeypatch.setattr(settings, "EVIDENCE_DIR", evidence)

    # The minimum the refresh needs to have something to preserve and
    # something to restore: the accounts, and the restaurant rows the menus
    # hang off. The menu items themselves are what the refresh rebuilds.
    for index, config in enumerate(RESTAURANT_CONFIGS):
        staff = User(
            email=config["email"],
            password_hash="x",
            role=UserRole.RESTAURANT.value,
            full_name=f"{config['name']} Manager",
        )
        session.add(staff)
        session.add(
            Restaurant(
                name=config["name"],
                description="seeded for a test",
                cuisine_type=config["cuisine"],
                address=config["address"],
                rating=config["rating"],
                is_active=True,
            )
        )

    customer = User(
        email="c@test.local",
        password_hash="x",
        role=UserRole.CUSTOMER.value,
        full_name="Customer",
    )
    courier = User(
        email="d@test.local",
        password_hash="x",
        role=UserRole.DELIVERY_PARTNER.value,
        full_name="Courier",
    )
    session.add_all([customer, courier])
    session.flush()
    session.add(CustomerProfile(user_id=customer.id))
    session.add(DeliveryPartnerProfile(user_id=courier.id, vehicle_type="BIKE"))

    for key, value in settings_service.DEFAULTS.items():
        settings_service.set_setting(session, key, value)
    session.commit()

    # Build the menus from the catalogue, which is also what the refresh does.
    demo_refresh._restore_catalogue(session)
    session.commit()
    settings_service.invalidate_cache()

    try:
        yield session
    finally:
        session.close()
        engine.dispose()
        settings_service.invalidate_cache()


def count(db, model) -> int:
    return db.execute(select(func.count()).select_from(model)).scalar()


# ---------------------------------------------------------------------------
# What survives
# ---------------------------------------------------------------------------

def test_accounts_and_restaurants_survive(db_session):
    """If these went, one-click demo entry would break silently."""
    users_before = count(db_session, User)
    restaurants_before = count(db_session, Restaurant)
    assert users_before > 0 and restaurants_before > 0

    demo_refresh.refresh_demo_data(db_session)

    assert count(db_session, User) == users_before
    assert count(db_session, Restaurant) == restaurants_before
    assert count(db_session, CustomerProfile) > 0
    assert count(db_session, DeliveryPartnerProfile) > 0


def test_every_seeded_dish_is_present_afterwards(db_session):
    demo_refresh.refresh_demo_data(db_session)

    for config in RESTAURANT_CONFIGS:
        restaurant = db_session.execute(
            select(Restaurant).where(Restaurant.name == config["name"])
        ).scalar_one_or_none()
        assert restaurant is not None, config["name"]
        names = {
            item.name
            for item in db_session.execute(
                select(MenuItem).where(MenuItem.restaurant_id == restaurant.id)
            ).scalars()
        }
        for seeded in config["menu"]:
            assert seeded[0] in names


# ---------------------------------------------------------------------------
# What goes
# ---------------------------------------------------------------------------

def test_every_transactional_table_is_emptied(db_session):
    """Asserted across the metadata rather than a chosen few.

    A table added later is cleared by default, and this test is what says so.
    """
    demo_refresh.refresh_demo_data(db_session)

    for table in Base.metadata.sorted_tables:
        if table.name in demo_refresh.PRESERVED_TABLES:
            continue
        remaining = db_session.execute(
            select(func.count()).select_from(table)
        ).scalar()
        assert remaining == 0, f"{table.name} still holds {remaining} row(s)"


def test_trust_scores_go_back_to_level(db_session):
    """The ledger they were derived from has just been deleted.

    A cached score that survived would claim a history that no longer exists.
    """
    profile = db_session.execute(select(CustomerProfile)).scalars().first()
    profile.fraud_score = 41
    db_session.commit()

    demo_refresh.refresh_demo_data(db_session)
    db_session.expire_all()

    for model in (CustomerProfile, DeliveryPartnerProfile, Restaurant):
        for row in db_session.execute(select(model)).scalars():
            assert row.fraud_score == INITIAL_TRUST_SCORE


def test_evidence_photographs_are_deleted(db_session):
    """Rows and files are two stores. Emptying one leaves orphans in the other."""
    evidence = settings.EVIDENCE_DIR
    nested = evidence / "2026" / "12"
    nested.mkdir(parents=True, exist_ok=True)
    planted = nested / "left-behind.jpg"
    planted.write_bytes(b"not really a photograph")
    assert planted.is_file()

    demo_refresh.refresh_demo_data(db_session)

    assert not planted.exists()
    assert not any(p.is_file() for p in evidence.rglob("*"))


# ---------------------------------------------------------------------------
# What is put back
# ---------------------------------------------------------------------------

def test_a_dish_a_visitor_added_is_removed(db_session):
    restaurant = db_session.execute(select(Restaurant)).scalars().first()
    db_session.add(
        MenuItem(
            restaurant_id=restaurant.id,
            name="Free Lunch (added by a visitor)",
            description="junk",
            price=0,
            category="Junk",
            is_available=True,
        )
    )
    db_session.commit()

    demo_refresh.refresh_demo_data(db_session)

    leftover = db_session.execute(
        select(MenuItem).where(MenuItem.name == "Free Lunch (added by a visitor)")
    ).scalars().first()
    assert leftover is None


def test_an_edited_dish_is_restored(db_session):
    config = RESTAURANT_CONFIGS[0]
    name, description, price, category, _image, _mappings = config["menu"][0]

    restaurant = db_session.execute(
        select(Restaurant).where(Restaurant.name == config["name"])
    ).scalar_one()
    item = db_session.execute(
        select(MenuItem).where(
            MenuItem.restaurant_id == restaurant.id, MenuItem.name == name
        )
    ).scalars().one()

    item.price = 0
    item.description = "defaced"
    item.is_available = False
    db_session.commit()

    demo_refresh.refresh_demo_data(db_session)
    db_session.expire_all()

    restored = db_session.execute(
        select(MenuItem).where(
            MenuItem.restaurant_id == restaurant.id, MenuItem.name == name
        )
    ).scalars().one()
    assert restored.price == price
    assert restored.description == description
    assert restored.is_available is True


def test_detection_mappings_come_back(db_session):
    """Without these the ingredient detector has nothing to check against."""
    demo_refresh.refresh_demo_data(db_session)
    assert count(db_session, MenuItemDetectionMapping) > 0


def test_admin_settings_go_back_to_defaults(db_session):
    settings_service.set_setting(db_session, "max_refund_percentage", 0)
    db_session.commit()
    assert settings_service.get_setting(db_session, "max_refund_percentage") == 0

    demo_refresh.refresh_demo_data(db_session)

    assert (
        settings_service.get_setting(db_session, "max_refund_percentage")
        == settings_service.DEFAULTS["max_refund_percentage"]
    )


# ---------------------------------------------------------------------------
# When it runs
# ---------------------------------------------------------------------------

def test_a_database_that_has_never_refreshed_is_not_wiped_immediately(db_session):
    """Otherwise seeding and then starting the app would destroy the seed."""
    settings_service.set_setting(db_session, demo_refresh.LAST_REFRESH_KEY, None)
    db_session.commit()
    settings_service.invalidate_cache()

    assert demo_refresh.is_due(db_session) is False
    # ...and it has recorded the moment, so the clock starts now.
    assert demo_refresh.last_refresh_at(db_session) is not None


def test_it_is_due_once_the_interval_has_passed(db_session):
    stale = datetime.now(timezone.utc) - timedelta(
        hours=demo_refresh.REFRESH_INTERVAL_HOURS + 1
    )
    settings_service.set_setting(
        db_session, demo_refresh.LAST_REFRESH_KEY, stale.isoformat()
    )
    db_session.commit()
    settings_service.invalidate_cache()

    assert demo_refresh.is_due(db_session) is True


def test_it_is_not_due_before_the_interval(db_session):
    recent = datetime.now(timezone.utc) - timedelta(hours=1)
    settings_service.set_setting(
        db_session, demo_refresh.LAST_REFRESH_KEY, recent.isoformat()
    )
    db_session.commit()
    settings_service.invalidate_cache()

    assert demo_refresh.is_due(db_session) is False
