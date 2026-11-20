"""Menu items and their ingredient mappings.

The mappings are what make a complaint checkable. At complaint time the
pipeline builds an expected multiset from the order:

    expected[class] += min_expected_count * line.quantity

and compares it against what the detector found in the photograph. A dish with
no mappings cannot be checked at all, so validation here is strict: every class
must be one the model actually knows, and exactly one must be marked primary so
a claim can be classified as MAJOR (a whole dish) or MINOR (an ingredient).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Dict, Iterable, List, Sequence, Set

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from backend.models.entities import MenuItem, MenuItemDetectionMapping
from backend.models.enums import IngredientMeasurement
from backend.services import detector_classes, settings_service


def validate_mappings(mappings: Sequence) -> List[Dict[str, object]]:
    """Check and canonicalise a set of mappings for one dish.

    Returns dicts ready to build MenuItemDetectionMapping rows.
    Raises HTTPException(400) with an explanation the UI can show directly.
    """
    if not mappings:
        return []

    cleaned: List[Dict[str, object]] = []
    seen: Dict[str, str] = {}
    unknown: List[str] = []

    for mapping in mappings:
        raw_name = (mapping.expected_ingredient_or_class or "").strip()
        canonical = detector_classes.normalise_class(raw_name)

        if canonical is None:
            unknown.append(raw_name)
            continue

        if canonical in seen:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"'{canonical}' is listed twice. Use one entry per "
                    f"ingredient and set its expected count instead."
                ),
            )
        seen[canonical] = raw_name

        measurement = (
            getattr(mapping, "measurement", None) or IngredientMeasurement.COUNTED.value
        )
        if measurement not in (
            IngredientMeasurement.COUNTED.value, IngredientMeasurement.PRESENCE.value
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"'{canonical}' has an unknown measurement mode '{measurement}'.",
            )

        # A presence-only ingredient has no meaningful count: a garnish produces
        # an arbitrary number of boxes, so counting it would be noise.
        count = (
            int(mapping.min_expected_count or 1)
            if measurement == IngredientMeasurement.COUNTED.value
            else 1
        )

        cleaned.append({
            "expected_ingredient_or_class": canonical,
            "min_expected_count": count,
            "measurement": measurement,
            "is_primary": bool(mapping.is_primary),
            "is_removable": bool(getattr(mapping, "is_removable", False)),
        })

    if unknown:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "These ingredients cannot be detected by the model and cannot "
                f"be used: {', '.join(sorted(set(unknown)))}. "
                "Choose from the supported ingredient list."
            ),
        )

    primaries = [m for m in cleaned if m["is_primary"]]

    if len(primaries) > 1:
        names = ", ".join(str(m["expected_ingredient_or_class"]) for m in primaries)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Only one ingredient can represent the whole dish, but {names} "
                "are all marked as the main ingredient."
            ),
        )

    if not primaries:
        if len(cleaned) == 1:
            # Unambiguous: the only ingredient is the dish.
            cleaned[0]["is_primary"] = True
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Mark one ingredient as the main one -- the item that "
                    "represents the whole dish. Without it, a customer "
                    "reporting the whole dish missing cannot be told apart "
                    "from one reporting a missing ingredient."
                ),
            )

    primary = next(m for m in cleaned if m["is_primary"])
    if primary["is_removable"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"'{primary['expected_ingredient_or_class']}' represents the whole "
                "dish, so it cannot also be something the customer removes."
            ),
        )

    return cleaned


def replace_detection_mappings(
    db: Session,
    menu_item: MenuItem,
    mappings: Sequence,
) -> List[MenuItemDetectionMapping]:
    """Swap a dish's mappings for a new set. Caller commits."""
    cleaned = validate_mappings(mappings)

    db.query(MenuItemDetectionMapping).filter(
        MenuItemDetectionMapping.menu_item_id == menu_item.id
    ).delete(synchronize_session=False)

    created = []
    for entry in cleaned:
        row = MenuItemDetectionMapping(
            menu_item_id=menu_item.id,
            expected_ingredient_or_class=entry["expected_ingredient_or_class"],
            detector_model=detector_classes.DETECTOR_MODEL,
            min_expected_count=entry["min_expected_count"],
            measurement=entry["measurement"],
            is_primary=entry["is_primary"],
            is_removable=entry["is_removable"],
            notes=f"Detected class: {entry['expected_ingredient_or_class']}",
        )
        db.add(row)
        created.append(row)

    db.flush()
    return created


def serialise_menu_item(menu_item: MenuItem) -> Dict[str, object]:
    """Menu item plus its mappings, for the restaurant console."""
    mappings = sorted(
        menu_item.detection_mappings,
        key=lambda m: (not m.is_primary, m.expected_ingredient_or_class),
    )
    return {
        "id": menu_item.id,
        "restaurant_id": menu_item.restaurant_id,
        "name": menu_item.name,
        "description": menu_item.description,
        "price": menu_item.price,
        "category": menu_item.category,
        "image_url": menu_item.image_url,
        "is_available": menu_item.is_available,
        "detection_mappings": [
            {
                "id": m.id,
                "expected_ingredient_or_class": m.expected_ingredient_or_class,
                "min_expected_count": m.min_expected_count,
                "measurement": m.measurement,
                "is_primary": m.is_primary,
                "is_removable": m.is_removable,
            }
            for m in mappings
        ],
        "is_detection_unsupported": len(mappings) == 0,
    }


@dataclass
class IngredientExpectation:
    """What one ingredient of one order line should look like in a photo."""
    detector_class: str
    measurement: str
    # Total across the line: min_expected_count x quantity. Always 1 for
    # PRESENCE ingredients, where only "is it there" is asked.
    expected_count: int
    is_primary: bool
    # The customer asked for this to be left out. Finding it in the photo is a
    # positive detection and proves the restaurant got the order wrong.
    is_excluded: bool = False


@dataclass
class LineExpectation:
    order_item_id: str
    menu_item_id: str
    item_name: str
    quantity: int
    unit_price: Decimal
    ingredients: List[IngredientExpectation] = field(default_factory=list)

    @property
    def primary(self) -> IngredientExpectation | None:
        return next((i for i in self.ingredients if i.is_primary), None)

    def find(self, detector_class: str) -> IngredientExpectation | None:
        lowered = (detector_class or "").strip().lower()
        return next(
            (i for i in self.ingredients if i.detector_class.lower() == lowered), None
        )


def build_order_expectation(order_items: Iterable) -> List[LineExpectation]:
    """What the photograph of this order should contain, line by line.

    This is the only ground truth available for order contents: the dispatch
    photograph shows a sealed package, so no model can see what was packed.

    Customer exclusions are applied here. An excluded ingredient is not
    expected to be present -- it is expected to be *absent*, and finding it is
    the discrepancy.
    """
    lines: List[LineExpectation] = []

    for item in order_items:
        menu_item = getattr(item, "menu_item", None)
        if menu_item is None:
            continue

        excluded = {
            e.excluded_ingredient_or_class.strip().lower()
            for e in getattr(item, "exclusions", []) or []
        }

        line = LineExpectation(
            order_item_id=item.id,
            menu_item_id=item.menu_item_id,
            item_name=item.item_name,
            quantity=item.quantity,
            unit_price=item.item_price,
        )

        for mapping in menu_item.detection_mappings:
            cls = mapping.expected_ingredient_or_class
            is_counted = mapping.measurement == IngredientMeasurement.COUNTED.value
            line.ingredients.append(
                IngredientExpectation(
                    detector_class=cls,
                    measurement=mapping.measurement,
                    expected_count=(
                        mapping.min_expected_count * item.quantity if is_counted else 1
                    ),
                    is_primary=mapping.is_primary,
                    is_excluded=cls.strip().lower() in excluded,
                )
            )

        lines.append(line)

    return lines


def expected_class_counts(lines: Iterable[LineExpectation]) -> Dict[str, int]:
    """Aggregate expected multiset across the order, COUNTED ingredients only.

    Excluded ingredients are left out: the customer asked for them not to be
    there, so they are not expected.
    """
    expected: Dict[str, int] = {}
    for line in lines:
        for ing in line.ingredients:
            if ing.is_excluded:
                continue
            if ing.measurement != IngredientMeasurement.COUNTED.value:
                continue
            expected[ing.detector_class] = (
                expected.get(ing.detector_class, 0) + ing.expected_count
            )
    return expected


def expected_presence_classes(lines: Iterable[LineExpectation]) -> Set[str]:
    """Ingredients that should simply be visible, without a count."""
    return {
        ing.detector_class
        for line in lines
        for ing in line.ingredients
        if ing.measurement == IngredientMeasurement.PRESENCE.value and not ing.is_excluded
    }


def excluded_classes(lines: Iterable[LineExpectation]) -> Set[str]:
    """Ingredients the customer asked to leave out.

    Detecting any of these in the complaint photograph is the one verification
    in this system that rests on positive evidence rather than absence.
    """
    return {
        ing.detector_class
        for line in lines
        for ing in line.ingredients
        if ing.is_excluded
    }


def count_tolerance(expected_count: int, db: Session | None = None) -> int:
    """How short a count may run before it counts as a real discrepancy.

    The detector merges overlapping objects and misses occluded ones, so an
    honest plate of 8 gulab jamun is routinely detected as 7. The allowance is
    therefore proportional -- roughly 15%, configurable from Admin -> Settings
    -- which scales the way detector error actually behaves: more objects in
    frame, more of them missed.

    It is **purely** proportional. The rule used to carry a floor of one item,
    which meant a three-burger order delivered with two burgers satisfied
    ``2 >= 3 - 1`` and was reported as verified-present: the single commonest
    genuine complaint could never be upheld. Below seven expected items the
    allowance is now zero, and one missing item is a discrepancy.
    """
    percent = (
        settings_service.get_float(db, settings_service.COUNT_TOLERANCE_PERCENT, 0.15)
        if db is not None
        else float(settings_service.DEFAULTS[settings_service.COUNT_TOLERANCE_PERCENT])
    )
    return max(0, round(expected_count * percent))
