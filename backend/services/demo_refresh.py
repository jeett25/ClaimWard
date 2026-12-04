"""Put the demonstration back to a clean state.

The product is deployed so that anybody can look around, which means anybody
can also leave it in a state the next visitor lands on. One person setting the
refund ceiling to zero, or renaming a dish, or abandoning forty half-finished
orders, is enough to make the whole thing look broken to the person after them.

So every 24 hours the transactional state is wiped and the catalogue restored.

What is KEPT, deliberately:

    the users, their profiles and their addresses, so the one-click demo
    entry keeps working and nobody has to reseed to sign in;

    the restaurant rows themselves, so the staff accounts stay attached to
    the restaurant they manage.

Everything else goes. The table list is derived from the metadata rather than
written out, so a table added later is cleared by default: for a demo reset the
safe direction is to forget too much rather than too little.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from backend.core.config import settings
from backend.models.entities import (
    Base,
    CustomerProfile,
    DeliveryPartnerProfile,
    MenuItem,
    MenuItemDetectionMapping,
    Restaurant,
    INITIAL_TRUST_SCORE,
)
from backend.services import settings_service
from backend.services.demo_catalog import (
    PRIMARY_DETECTION_CLASS,
    RESTAURANT_CONFIGS,
    mapping_rules,
)

logger = logging.getLogger(__name__)

REFRESH_INTERVAL_HOURS = 24

# The key the last-refresh timestamp is stored under. It lives in
# application_settings so the schedule survives a restart and is not reset by
# the refresh itself.
LAST_REFRESH_KEY = "demo_last_refresh_at"

# Tables the refresh leaves alone. Everything else in the metadata is emptied.
PRESERVED_TABLES = {
    "users",
    "customer_profiles",
    "delivery_partner_profiles",
    "customer_addresses",
    "restaurants",
    "restaurant_staff",
    "application_settings",
    # Restored from the catalogue rather than merely emptied, below.
    "menu_items",
    "menu_item_detection_mappings",
}


def _clear_transactional_tables(db: Session) -> int:
    """Empty every table that is not preserved, children before parents."""
    removed = 0
    for table in reversed(Base.metadata.sorted_tables):
        if table.name in PRESERVED_TABLES:
            continue
        result = db.execute(delete(table))
        removed += result.rowcount or 0
    return removed


def _reset_trust_scores(db: Session) -> None:
    """Everybody starts level again.

    The ledger those scores were derived from has just been deleted, so the
    cached figure has to be put back by hand or it would claim a history that
    no longer exists.
    """
    for model in (CustomerProfile, DeliveryPartnerProfile, Restaurant):
        db.execute(update(model).values(fraud_score=INITIAL_TRUST_SCORE))


def _restore_catalogue(db: Session) -> dict:
    """Put every menu back to the seeded definition.

    Dishes a visitor added are removed, and edits to a seeded dish's name,
    price, description, category or photograph are undone. A restaurant
    manager in a demonstration is free to experiment precisely because none of
    it survives the night.
    """
    stats = {"restored": 0, "removed": 0, "missing_restaurants": 0}

    for config in RESTAURANT_CONFIGS:
        restaurant = db.execute(
            select(Restaurant).where(Restaurant.name == config["name"])
        ).scalar_one_or_none()
        if restaurant is None:
            # The database was never seeded, or was seeded with other names.
            # Not this function's job to invent one.
            stats["missing_restaurants"] += 1
            continue

        seeded_names = {item[0] for item in config["menu"]}

        # Anything not in the catalogue was added by a visitor.
        extras = db.execute(
            select(MenuItem).where(
                MenuItem.restaurant_id == restaurant.id,
                MenuItem.name.notin_(seeded_names),
            )
        ).scalars().all()
        for extra in extras:
            db.execute(
                delete(MenuItemDetectionMapping).where(
                    MenuItemDetectionMapping.menu_item_id == extra.id
                )
            )
            db.delete(extra)
            stats["removed"] += 1

        for name, description, price, category, image_file, mappings in config["menu"]:
            item = db.execute(
                select(MenuItem).where(
                    MenuItem.restaurant_id == restaurant.id,
                    MenuItem.name == name,
                )
            ).scalars().first()

            image_url = f"/api/storage/menu/{image_file}"

            if item is None:
                item = MenuItem(restaurant_id=restaurant.id, name=name)
                db.add(item)

            # Every column is set BEFORE the flush. An earlier version flushed
            # on creation and assigned afterwards, which tripped the NOT NULL
            # on price the moment a dish had to be recreated rather than
            # merely corrected.
            item.description = description
            item.price = price
            item.category = category
            item.image_url = image_url
            item.is_available = True
            item.is_archived = False
            db.flush()
            stats["restored"] += 1

            # Rebuild the detection mappings outright. Comparing them field by
            # field would be more code for no benefit: there are a handful per
            # dish and nothing else references them.
            db.execute(
                delete(MenuItemDetectionMapping).where(
                    MenuItemDetectionMapping.menu_item_id == item.id
                )
            )
            primary_class = PRIMARY_DETECTION_CLASS.get(name)
            for ing_class, min_count in mappings:
                is_primary = ing_class == primary_class
                measurement, is_removable = mapping_rules(ing_class, is_primary)
                db.add(
                    MenuItemDetectionMapping(
                        menu_item_id=item.id,
                        expected_ingredient_or_class=ing_class,
                        detector_model="ingredients_detect",
                        min_expected_count=min_count if measurement == "COUNTED" else 1,
                        measurement=measurement,
                        is_primary=is_primary,
                        is_removable=is_removable,
                        notes=f"Detected class: {ing_class}",
                    )
                )

    return stats


def _clear_evidence_files() -> int:
    """Delete the stored photographs the deleted rows pointed at.

    Rows and files are two stores, and emptying one without the other leaves
    orphans that accumulate until the disk fills.
    """
    evidence_dir = settings.EVIDENCE_DIR
    if not evidence_dir.exists():
        return 0

    removed = 0
    for path in sorted(evidence_dir.rglob("*"), reverse=True):
        try:
            if path.is_file():
                path.unlink()
                removed += 1
            elif path.is_dir():
                path.rmdir()
        except OSError as exc:
            # One stubborn file must not abandon the rest of the refresh.
            logger.warning("demo refresh: could not remove %s: %s", path, exc)
    return removed


def refresh_demo_data(db: Session) -> dict:
    """Wipe the transactional state and restore the catalogue.

    Returns a summary for the log. Raises nothing it can help: a refresh that
    fails must not take the application down with it.
    """
    started = datetime.now(timezone.utc)

    rows = _clear_transactional_tables(db)
    _reset_trust_scores(db)
    catalogue = _restore_catalogue(db)
    db.commit()

    files = _clear_evidence_files()

    # Admin settings back to the defaults, so a threshold somebody changed out
    # of curiosity does not quietly govern every later visitor's complaint.
    settings_service.reset_to_defaults(db)
    settings_service.set_setting(db, LAST_REFRESH_KEY, started.isoformat())
    db.commit()
    settings_service.invalidate_cache()

    summary = {
        "rows_deleted": rows,
        "evidence_files_deleted": files,
        "menu_items_restored": catalogue["restored"],
        "menu_items_removed": catalogue["removed"],
        "at": started.isoformat(),
    }
    logger.info("demo refresh complete: %s", summary)
    return summary


def last_refresh_at(db: Session) -> Optional[datetime]:
    raw = settings_service.get_setting(db, LAST_REFRESH_KEY)
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return None
    # A value written before this code existed may be naive.
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def is_due(db: Session) -> bool:
    previous = last_refresh_at(db)
    if previous is None:
        # Never refreshed. Record the moment rather than wiping a database
        # somebody has just seeded and is about to demonstrate from.
        settings_service.set_setting(
            db, LAST_REFRESH_KEY, datetime.now(timezone.utc).isoformat()
        )
        db.commit()
        return False
    age = datetime.now(timezone.utc) - previous
    return age >= timedelta(hours=REFRESH_INTERVAL_HOURS)
