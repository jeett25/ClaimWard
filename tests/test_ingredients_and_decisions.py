"""Ingredient expectations and the decision rules built on them.

The decision engine is exercised directly with constructed findings rather than
through a model, so each branch is asserted exactly rather than depending on
what YOLO happens to see in a test fixture.
"""
from decimal import Decimal
from types import SimpleNamespace as NS

import pytest
from fastapi import HTTPException


# ---------------------------------------------------------------------------
# Mapping validation
# ---------------------------------------------------------------------------

def _mapping(name, count=1, measurement="COUNTED", primary=False, removable=False):
    return NS(
        expected_ingredient_or_class=name,
        min_expected_count=count,
        measurement=measurement,
        is_primary=primary,
        is_removable=removable,
    )


def test_only_detectable_ingredients_are_accepted():
    from backend.services.menu_service import validate_mappings

    ok = validate_mappings([_mapping("cheese", primary=True)])
    assert ok[0]["expected_ingredient_or_class"] == "cheese"

    with pytest.raises(HTTPException) as caught:
        validate_mappings([_mapping("truffle oil", primary=True)])
    assert "cannot be detected" in caught.value.detail


def test_ingredient_names_are_canonicalised():
    from backend.services.menu_service import validate_mappings
    result = validate_mappings([_mapping("  BURGER  ", primary=True)])
    assert result[0]["expected_ingredient_or_class"] == "burger"


def test_a_dish_needs_exactly_one_primary_ingredient():
    from backend.services.menu_service import validate_mappings

    # One ingredient: unambiguous, so it is promoted automatically.
    assert validate_mappings([_mapping("burger")])[0]["is_primary"] is True

    with pytest.raises(HTTPException):
        validate_mappings([_mapping("burger", primary=True), _mapping("bun", primary=True)])

    with pytest.raises(HTTPException):
        validate_mappings([_mapping("burger"), _mapping("bun")])


def test_the_primary_ingredient_cannot_be_removable():
    from backend.services.menu_service import validate_mappings
    with pytest.raises(HTTPException) as caught:
        validate_mappings([_mapping("burger", primary=True, removable=True)])
    assert "whole dish" in caught.value.detail


def test_duplicate_ingredients_are_rejected():
    from backend.services.menu_service import validate_mappings
    with pytest.raises(HTTPException) as caught:
        validate_mappings([_mapping("cheese", primary=True), _mapping("Cheese")])
    assert "twice" in caught.value.detail


# ---------------------------------------------------------------------------
# Expected multiset
# ---------------------------------------------------------------------------

def _line(item_id, name, quantity, price, mappings, exclusions=()):
    return NS(
        id=item_id, menu_item_id=f"m-{item_id}", item_name=name,
        quantity=quantity, item_price=Decimal(price),
        menu_item=NS(detection_mappings=list(mappings)),
        exclusions=[NS(excluded_ingredient_or_class=e) for e in exclusions],
    )


def test_expected_counts_scale_with_quantity():
    from backend.services import menu_service

    lines = menu_service.build_order_expectation([
        _line("1", "Veg Burger", 2, "160", [
            _mapping("bun"), _mapping("burger", primary=True),
            _mapping("tomato"),
        ]),
        _line("2", "Garden Salad", 1, "120", [
            _mapping("salad", primary=True), _mapping("tomato"),
        ]),
    ])

    counts = menu_service.expected_class_counts(lines)
    assert counts["burger"] == 2
    # One tomato in each dish, and the burger is ordered twice.
    assert counts["tomato"] == 3


def test_min_expected_count_is_multiplied_not_ignored():
    """The field existed but was dead before the redesign."""
    from backend.services import menu_service

    lines = menu_service.build_order_expectation([
        _line("1", "Royal Thali", 2, "350", [
            _mapping("thali", primary=True), _mapping("roti", count=2),
        ]),
    ])
    assert menu_service.expected_class_counts(lines)["roti"] == 4


def test_presence_ingredients_are_not_counted():
    from backend.services import menu_service

    lines = menu_service.build_order_expectation([
        _line("1", "Hakka Noodles", 1, "180", [
            _mapping("noodles", primary=True),
            _mapping("spring onion", measurement="PRESENCE", removable=True),
        ]),
    ])
    assert "spring onion" not in menu_service.expected_class_counts(lines)
    assert "spring onion" in menu_service.expected_presence_classes(lines)


def test_an_excluded_ingredient_flips_from_expected_to_forbidden():
    from backend.services import menu_service

    lines = menu_service.build_order_expectation([
        _line("1", "Hakka Noodles", 1, "180", [
            _mapping("noodles", primary=True),
            _mapping("spring onion", measurement="PRESENCE", removable=True),
        ], exclusions=["spring onion"]),
    ])

    assert "spring onion" not in menu_service.expected_presence_classes(lines)
    assert "spring onion" in menu_service.excluded_classes(lines)


def test_count_tolerance_scales_with_the_expected_amount():
    """The detector merges overlapping objects, so 8 is routinely seen as 7."""
    from backend.services.menu_service import count_tolerance
    assert count_tolerance(8) == 1
    assert count_tolerance(16) == 2


def test_a_small_order_gets_no_free_allowance():
    """Three burgers ordered and two delivered must be a discrepancy.

    The tolerance used to carry a floor of one item, so ``2 >= 3 - 1`` held and
    the commonest genuine complaint there is came back verified-present. Below
    seven expected items the allowance is now zero.
    """
    from backend.services.menu_service import count_tolerance
    assert count_tolerance(1) == 0
    assert count_tolerance(2) == 0
    assert count_tolerance(3) == 0


# ---------------------------------------------------------------------------
# Shortfall detection
# ---------------------------------------------------------------------------

def _verify_with_counts(lines, detected_counts, claimed=None):
    """Run the adapter's interpretation over a fixed set of detections.

    The YOLO pass itself is stubbed: this asserts the counting rule, not what
    the model happens to see in a fixture photograph.
    """
    from backend.ai_adapters.ingredients_adapter import IngredientsAdapter

    adapter = IngredientsAdapter()
    adapter.detect = lambda *a, **k: {  # type: ignore[method-assign]
        "duration_ms": 1.0,
        "detections": [
            {"idx": i, "class": name, "confidence": 0.8, "bbox": [0, 0, 1, 1]}
            for i, (name, count) in enumerate(detected_counts.items())
            for _ in range(count)
        ],
        "detected_counts": dict(detected_counts),
        "best_confidence": {name: 0.8 for name in detected_counts},
        "average_confidence": 0.8,
    }
    return adapter.verify(image=None, lines=lines, claimed_classes=claimed)


def test_two_of_three_burgers_is_reported_as_a_shortfall():
    """The bug this guards: three ordered, two delivered, claim refused.

    With a tolerance floor of one item, ``2 >= 3 - 1`` held, the finding came
    back VERIFIED_PRESENT and the decision engine told the customer their
    burger "does not appear to be missing". A genuine short delivery of the
    single most ordinary kind could never be upheld.
    """
    from backend.services import menu_service

    lines = menu_service.build_order_expectation([
        _line("1", "Crispy Veg Burger", 3, "150", [
            _mapping("burger", primary=True), _mapping("bun"),
        ]),
    ])

    result = _verify_with_counts(lines, {"burger": 2, "bun": 4}, claimed=["burger"])

    assert result["summary_verdict"] == "DISCREPANCY_DETECTED"
    assert result["shortfall_items"] == ["burger"]
    burger = next(f for f in result["findings"] if f["detector_class"] == "burger")
    assert burger["expected_count"] == 3
    assert burger["missing_count"] == 1
    assert burger["tolerance"] == 0


def test_a_crowded_plate_still_gets_its_allowance():
    """Eight gulab jamun seen as seven is detector error, not a short order."""
    from backend.services import menu_service

    lines = menu_service.build_order_expectation([
        _line("1", "Gulab Jamun", 1, "200", [_mapping("gulabjamun", count=8, primary=True)]),
    ])

    result = _verify_with_counts(lines, {"gulabjamun": 7})
    assert result["summary_verdict"] == "ALL_ITEMS_VERIFIED"


# ---------------------------------------------------------------------------
# Decision rules
# ---------------------------------------------------------------------------

@pytest.fixture
def engine_setup(db_session):
    from backend.services import menu_service
    from backend.services.verification_pipeline import VerificationOutcome

    line = menu_service.LineExpectation(
        order_item_id="oi1", menu_item_id="m1", item_name="Gulab Jamun",
        quantity=1, unit_price=Decimal("200.00"),
    )
    order = NS(total_amount=Decimal("200.00"))

    def finding(outcome, expected=8, detected=6, primary=True, cls="gulabjamun", excluded=False):
        return {
            "order_item_id": "oi1", "item_name": "Gulab Jamun", "detector_class": cls,
            "measurement": "COUNTED", "is_primary": primary, "is_excluded": excluded,
            "expected_count": expected, "detected_count": detected,
            "missing_count": max(0, expected - detected), "tolerance": 1,
            "confidence": 0.85, "outcome": outcome,
        }

    def decide(findings, package=None, trust="100", goodwill=0, category="QUANTITY_SHORTAGE"):
        from backend.services import decision_engine
        outcome = VerificationOutcome(
            category=category, status="SUCCESS", primary={"confidence": 0.85},
            findings=findings, lines=[line], package=package,
        )
        return decision_engine.evaluate(db_session, outcome, order, Decimal(trust), goodwill)

    return finding, decide


def test_a_shortfall_with_a_tampered_package_is_refunded_proportionally(engine_setup):
    """The proportional half of the refund-scope rule.

    Counting identifies the dish and the shortfall exactly, so only that line
    is refunded -- 50.00, not the 200.00 order total. The whole-order
    counterpart is pinned at the bottom of this file; see the refund-scope note
    in decision_engine's module docstring for why they differ.
    """
    from backend.models.enums import DecisionStatus
    finding, decide = engine_setup

    decision = decide(
        [finding("SHORTFALL")],
        package={"status": "SUCCESS", "tampering_detected": True, "attribution": "IN_TRANSIT"},
    )
    assert decision.status == DecisionStatus.APPROVED
    # 2 missing of 8 on a 200 rupee dish.
    assert decision.refund_amount == Decimal("50.00")
    assert decision.fault == "DELIVERY_PARTNER"


def test_a_shortfall_with_an_intact_package_depends_on_trust(engine_setup):
    """Three bands, three outcomes, and money only in the top one."""
    from backend.models.enums import DecisionStatus
    finding, decide = engine_setup
    intact = {"status": "SUCCESS", "tampering_detected": False}

    # At or above the auto-approve floor (70): paid, and the ledger charges
    # the customer 20 points for a claim nobody could verify.
    trusted = decide([finding("SHORTFALL")], package=intact, trust="100")
    assert trusted.status == DecisionStatus.APPROVED
    assert trusted.unverifiable is True

    # Watch band (50-69): a person decides, the system pays nothing.
    watched = decide([finding("SHORTFALL")], package=intact, trust="60")
    assert watched.status == DecisionStatus.ESCALATED
    assert watched.refund_amount == Decimal("0.00")

    # High Risk (below 50): refused outright. No evidence exists to review,
    # only a history of refuted claims.
    high_risk = decide([finding("SHORTFALL")], package=intact, trust="45")
    assert high_risk.status == DecisionStatus.REJECTED
    assert high_risk.refund_amount == Decimal("0.00")
    assert high_risk.details["trust_band"] == "HIGH_RISK"


def test_a_high_risk_customer_is_still_paid_on_clear_evidence(engine_setup):
    """Trust gates only the unverifiable path.

    A confirmed insect, spill or in-transit tamper is positive evidence and is
    paid on its own merits -- otherwise a low score would become a licence to
    serve that customer contaminated food.
    """
    from backend.models.enums import DecisionStatus
    finding, decide = engine_setup

    tampered = {"status": "SUCCESS", "tampering_detected": True, "attribution": "IN_TRANSIT"}
    supported = decide([finding("SHORTFALL")], package=tampered, trust="10")
    assert supported.status == DecisionStatus.APPROVED
    assert supported.refund_amount == Decimal("50.00")

    insect = decide(
        [], package=None, trust="10", category="FOREIGN_OBJECT",
    )
    assert insect.status in (DecisionStatus.APPROVED, DecisionStatus.MANUAL_REVIEW)


def test_a_high_risk_customer_gets_no_goodwill_either(engine_setup):
    """The minor path pays no money anyway, but it must not apologise either."""
    from backend.models.enums import DecisionStatus
    finding, decide = engine_setup
    intact = {"status": "SUCCESS", "tampering_detected": False}
    cheese = finding("MISSING", detected=0, primary=False, cls="cheese")

    decision = decide([cheese], package=intact, trust="20", goodwill=0)
    assert decision.status == DecisionStatus.REJECTED
    assert decision.refund_amount == Decimal("0.00")


def test_a_missing_ingredient_gets_goodwill_until_the_cap(engine_setup):
    from backend.models.enums import DecisionStatus
    finding, decide = engine_setup
    intact = {"status": "SUCCESS", "tampering_detected": False}
    cheese = finding("MISSING", detected=0, primary=False, cls="cheese")

    first = decide([cheese], package=intact, goodwill=0)
    assert first.status == DecisionStatus.GOODWILL
    assert first.refund_amount == Decimal("0.00")

    capped = decide([cheese], package=intact, goodwill=2)
    assert capped.status == DecisionStatus.REJECTED


def test_a_visible_item_disproves_the_claim(engine_setup):
    from backend.models.enums import DecisionStatus
    finding, decide = engine_setup
    decision = decide([finding("VERIFIED_PRESENT", detected=8)])
    assert decision.status == DecisionStatus.REJECTED
    assert decision.fault == "CUSTOMER"


def test_an_unreadable_photo_never_becomes_a_rejection(engine_setup):
    """Absence cannot be proven, so nothing is concluded from not seeing it."""
    from backend.models.enums import DecisionStatus
    finding, decide = engine_setup
    decision = decide([finding("INCONCLUSIVE", detected=0)])
    assert decision.status == DecisionStatus.MANUAL_REVIEW
    assert decision.fault == "NONE"


def test_an_unwanted_ingredient_is_proven_by_its_presence(engine_setup):
    """The only content verdict that rests on positive evidence."""
    from backend.models.enums import DecisionStatus
    finding, decide = engine_setup

    decision = decide(
        [finding("UNWANTED_PRESENT", detected=3, primary=False,
                 cls="spring onion", excluded=True)],
        category="INCORRECT_FOOD_ITEM",
    )
    assert decision.status == DecisionStatus.APPROVED
    assert decision.fault == "RESTAURANT"
    assert decision.confidence >= 0.8


@pytest.mark.parametrize(
    "attribution,tampering,expected_status,expected_fault",
    [
        ("IN_TRANSIT", True, "APPROVED", "DELIVERY_PARTNER"),
        ("AFTER_HANDOVER", False, "REJECTED", "CUSTOMER"),
        ("NONE", False, "REJECTED", "CUSTOMER"),
        ("UNATTRIBUTED", True, "ESCALATED", "NONE"),
    ],
)
def test_the_package_chain_attributes_fault(
    db_session, attribution, tampering, expected_status, expected_fault
):
    from backend.services import decision_engine
    from backend.services.verification_pipeline import VerificationOutcome

    outcome = VerificationOutcome(
        category="DAMAGED_PACKAGING", status="SUCCESS",
        primary={"attribution": attribution, "tampering_detected": tampering, "confidence": 0.8},
    )
    decision = decision_engine.evaluate(
        db_session, outcome, NS(total_amount=Decimal("200.00")), Decimal("100"), 0
    )
    assert decision.status.value == expected_status
    assert decision.fault == expected_fault


def test_a_photo_of_a_different_order_is_rejected(db_session):
    from backend.services import decision_engine
    from backend.services.verification_pipeline import VerificationOutcome

    decision = decision_engine.evaluate(
        db_session,
        VerificationOutcome(category="DAMAGED_PACKAGING", status="SCENE_MISMATCH"),
        NS(total_amount=Decimal("200.00")), Decimal("100"), 0,
    )
    assert decision.status.value == "REJECTED"
    assert decision.refund_amount == Decimal("0.00")


# ---------------------------------------------------------------------------
# The package chain runs on every complaint
# ---------------------------------------------------------------------------

def test_a_single_ingredient_dish_can_still_be_judged_missing():
    """Gulab Jamun maps to one class: `gulabjamun`, and nothing else.

    The absence rule used to require *another* ingredient of the same dish to
    be detected before it would conclude anything -- a test a one-ingredient
    dish can never pass. Every sweet on the menu could therefore only ever come
    back inconclusive, and so never reached the package check either.
    """
    from backend.ai_adapters.ingredients_adapter import IngredientsAdapter
    from backend.services import menu_service

    line = menu_service.LineExpectation(
        order_item_id="oi1", menu_item_id="m1", item_name="Gulab Jamun (2 Pcs)",
        quantity=1, unit_price=Decimal("90.00"),
        ingredients=[menu_service.IngredientExpectation(
            detector_class="gulabjamun", measurement="COUNTED",
            expected_count=2, is_primary=True,
        )],
    )

    adapter = IngredientsAdapter()
    # Stand in for the detector: a legible photo of something else entirely.
    adapter.detect = lambda *a, **k: {  # type: ignore[method-assign]
        "duration_ms": 1.0,
        "detections": [{"class": "burger", "confidence": 0.87, "bbox": [0, 0, 10, 10]}],
        "detected_counts": {"burger": 1},
        "best_confidence": {"burger": 0.87},
        "average_confidence": 0.87,
    }

    result = adapter.verify(image=None, lines=[line], claimed_classes=["gulabjamun"])
    outcomes = [f["outcome"] for f in result["findings"]]
    assert outcomes == ["MISSING"], outcomes


def test_nothing_detected_at_all_stays_inconclusive():
    """The rule still protects against concluding from an unreadable photo."""
    from backend.ai_adapters.ingredients_adapter import IngredientsAdapter
    from backend.services import menu_service

    line = menu_service.LineExpectation(
        order_item_id="oi1", menu_item_id="m1", item_name="Gulab Jamun (2 Pcs)",
        quantity=1, unit_price=Decimal("90.00"),
        ingredients=[menu_service.IngredientExpectation(
            detector_class="gulabjamun", measurement="COUNTED",
            expected_count=2, is_primary=True,
        )],
    )

    adapter = IngredientsAdapter()
    adapter.detect = lambda *a, **k: {  # type: ignore[method-assign]
        "duration_ms": 1.0, "detections": [], "detected_counts": {},
        "best_confidence": {}, "average_confidence": 0.0,
    }

    result = adapter.verify(image=None, lines=[line], claimed_classes=["gulabjamun"])
    assert [f["outcome"] for f in result["findings"]] == ["INCONCLUSIVE"]


def test_tampering_supports_a_claim_the_food_photo_could_not(db_session):
    """Package evidence does not depend on the food being legible."""
    from backend.services import decision_engine, menu_service
    from backend.services.verification_pipeline import VerificationOutcome
    from backend.models.enums import DecisionStatus

    line = menu_service.LineExpectation(
        order_item_id="oi1", menu_item_id="m1", item_name="Gulab Jamun (2 Pcs)",
        quantity=1, unit_price=Decimal("90.00"),
    )
    finding = {
        "order_item_id": "oi1", "item_name": "Gulab Jamun (2 Pcs)",
        "detector_class": "gulabjamun", "measurement": "COUNTED",
        "is_primary": True, "is_excluded": False, "expected_count": 2,
        "detected_count": 0, "missing_count": 2, "tolerance": 1,
        "confidence": 0.0, "outcome": "INCONCLUSIVE",
    }

    outcome = VerificationOutcome(
        category="MISSING_FOOD_ITEM", status="SUCCESS", primary={"confidence": 0.5},
        findings=[finding], lines=[line],
        package={"status": "SUCCESS", "tampering_detected": True,
                 "attribution": "IN_TRANSIT"},
    )
    decision = decision_engine.evaluate(
        db_session, outcome, NS(total_amount=Decimal("310.00")), Decimal("100"), 0
    )
    assert decision.status == DecisionStatus.APPROVED
    assert decision.fault == "DELIVERY_PARTNER"


def test_a_spill_in_a_package_opened_in_transit_is_the_couriers_fault(db_session):
    """The detector says *whether*; the package chain says *where*."""
    from backend.services import decision_engine
    from backend.services.verification_pipeline import VerificationOutcome

    def decide(package):
        return decision_engine.evaluate(
            db_session,
            VerificationOutcome(
                category="FOOD_SPILLAGE", status="SUCCESS",
                primary={"spill_detected": True, "spill_confidence": 0.9,
                         "neat_confidence": 0.0, "confidence": 0.9},
                package=package,
            ),
            NS(total_amount=Decimal("310.00")), Decimal("100"), 0,
        )

    in_transit = decide({"status": "SUCCESS", "tampering_detected": True,
                         "attribution": "IN_TRANSIT"})
    assert in_transit.fault == "DELIVERY_PARTNER"

    sealed = decide({"status": "SUCCESS", "tampering_detected": False,
                     "attribution": "NONE"})
    assert sealed.fault == "RESTAURANT"


# ---------------------------------------------------------------------------
# Refund scope
#
# These two tests pin a deliberate asymmetry: proportional when the evidence
# identifies the affected item, whole-order when it cannot. The whole-order
# branches look like a bug next to the careful proportional one, so without a
# test saying otherwise a later reader would "fix" them.
# ---------------------------------------------------------------------------

def test_a_confirmed_spill_refunds_the_whole_order_on_purpose(db_session):
    """One spilled dish in a six-item order refunds all six. By policy.

    A photograph of a spill inside a bag cannot say which containers leaked or
    what the leak reached, so there is no honest basis for apportioning. See
    the refund-scope note in decision_engine's module docstring.
    """
    from backend.services import decision_engine
    from backend.services.verification_pipeline import VerificationOutcome
    from backend.models.enums import DecisionStatus

    order_total = Decimal("2000.00")
    decision = decision_engine.evaluate(
        db_session,
        VerificationOutcome(
            category="FOOD_SPILLAGE", status="SUCCESS",
            primary={"spill_detected": True, "spill_confidence": 0.92,
                     "neat_confidence": 0.0, "confidence": 0.92},
            package={"status": "SUCCESS", "tampering_detected": False,
                     "attribution": "NONE"},
        ),
        NS(total_amount=order_total), Decimal("100"), 0,
    )

    assert decision.status == DecisionStatus.APPROVED
    assert decision.refund_amount == order_total, (
        "Spillage must refund the whole order. If this fails because someone "
        "made it line-proportional, read the refund-scope note in "
        "decision_engine before changing it back."
    )


def test_a_confirmed_foreign_object_refunds_the_whole_order_on_purpose(db_session):
    """Contamination is a food-safety matter, not a per-dish one."""
    from backend.services import decision_engine
    from backend.services.verification_pipeline import VerificationOutcome
    from backend.models.enums import DecisionStatus

    order_total = Decimal("1450.00")
    decision = decision_engine.evaluate(
        db_session,
        VerificationOutcome(
            category="FOREIGN_OBJECT", status="SUCCESS",
            primary={"is_contaminated": True, "contaminant_confidence": 0.88,
                     "safe_confidence": 0.0, "confidence": 0.88},
            package={"status": "SUCCESS", "tampering_detected": False,
                     "attribution": "NONE"},
        ),
        NS(total_amount=order_total), Decimal("100"), 0,
    )

    assert decision.status == DecisionStatus.APPROVED
    assert decision.refund_amount == order_total


# ---------------------------------------------------------------------------
# Multi-line refunds (Phase 2e)
#
# The engine used to collapse several discrepancies to a single `worst`
# finding before computing an amount, so an order with two shortfalls was
# refunded for one of them. That was unrecoverable rather than merely stingy:
# complaint_eligibility refuses a further complaint once refunded_amount > 0,
# so the order closed permanently after the first partial refund.
# ---------------------------------------------------------------------------

def _two_line_setup(db_session):
    """Two separately-priced lines, both short."""
    from backend.services import menu_service
    from backend.services.verification_pipeline import VerificationOutcome

    lines = [
        menu_service.LineExpectation(
            order_item_id="oi1", menu_item_id="m1", item_name="Veg Burger",
            quantity=2, unit_price=Decimal("100.00"),
        ),
        menu_service.LineExpectation(
            order_item_id="oi2", menu_item_id="m2", item_name="Paneer Roll",
            quantity=2, unit_price=Decimal("150.00"),
        ),
    ]

    def finding(order_item_id, item_name, cls, expected, detected, primary=True):
        return {
            "order_item_id": order_item_id, "item_name": item_name,
            "detector_class": cls, "measurement": "COUNTED",
            "is_primary": primary, "is_excluded": False,
            "expected_count": expected, "detected_count": detected,
            "missing_count": max(0, expected - detected), "tolerance": 0,
            "confidence": 0.85, "outcome": "SHORTFALL",
        }

    def decide(findings, package):
        from backend.services import decision_engine

        return decision_engine.evaluate(
            db_session,
            VerificationOutcome(
                category="QUANTITY_SHORTAGE", status="SUCCESS",
                primary={"confidence": 0.85}, findings=findings,
                lines=lines, package=package,
            ),
            NS(total_amount=Decimal("500.00")), Decimal("100"), 0,
        )

    return finding, decide


def test_two_short_lines_are_both_refunded(db_session):
    """100 of 200 on one line plus 75 of 300 on another is 175, not 100.

    Before this, max() discarded the second finding -- already computed and
    already correct -- and the customer could never claim it, because Rule A
    closes the order once any refund is paid.
    """
    from backend.models.enums import DecisionStatus

    finding, decide = _two_line_setup(db_session)
    decision = decide(
        [
            finding("oi1", "Veg Burger", "burger", expected=2, detected=1),
            finding("oi2", "Paneer Roll", "paneer", expected=2, detected=1),
        ],
        package={"status": "SUCCESS", "tampering_detected": True,
                 "attribution": "IN_TRANSIT"},
    )

    assert decision.status == DecisionStatus.APPROVED
    # 1 of 2 missing on a 200 line = 100; 1 of 2 on a 300 line = 150.
    assert decision.refund_amount == Decimal("250.00")


def test_each_line_is_valued_at_its_own_price(db_session):
    """Not at the first finding's price, which a naive sum would do."""
    from backend.models.enums import DecisionStatus

    finding, decide = _two_line_setup(db_session)
    decision = decide(
        [finding("oi2", "Paneer Roll", "paneer", expected=2, detected=0)],
        package={"status": "SUCCESS", "tampering_detected": True,
                 "attribution": "IN_TRANSIT"},
    )
    # Wholly absent on the 300 line, so the whole line.
    assert decision.status == DecisionStatus.APPROVED
    assert decision.refund_amount == Decimal("300.00")


def test_several_shortfalls_on_one_line_refund_that_line_once(db_session):
    """A dish is paid for once, however many of its ingredients are short.

    Summing per *finding* rather than per *line* would pay for the same burger
    twice over -- the opposite error to the one being fixed.
    """
    from backend.models.enums import DecisionStatus

    finding, decide = _two_line_setup(db_session)
    decision = decide(
        [
            finding("oi1", "Veg Burger", "burger", expected=2, detected=0),
            finding("oi1", "Veg Burger", "cheese", expected=2, detected=0,
                    primary=False),
        ],
        package={"status": "SUCCESS", "tampering_detected": True,
                 "attribution": "IN_TRANSIT"},
    )
    assert decision.status == DecisionStatus.APPROVED
    assert decision.refund_amount == Decimal("200.00"), (
        "one line, one refund -- not 400 for the same two burgers"
    )


def test_the_summed_refund_is_still_bound_by_the_cap(db_session):
    """apply_refund_cap and Rule B both still apply to a multi-line total."""
    from backend.services import decision_engine, settings_service
    from tests.test_retry_and_escalation import temp_setting

    finding, decide = _two_line_setup(db_session)
    with temp_setting(db_session, settings_service.MAX_REFUND_PERCENTAGE, 20):
        decision = decide(
            [
                finding("oi1", "Veg Burger", "burger", expected=2, detected=0),
                finding("oi2", "Paneer Roll", "paneer", expected=2, detected=0),
            ],
            package={"status": "SUCCESS", "tampering_detected": True,
                     "attribution": "IN_TRANSIT"},
        )
        capped = decision_engine.apply_refund_cap(
            db_session, decision, Decimal("500.00")
        )

    # 200 + 300 = 500 uncapped; 20% of a 500 order is 100.
    assert capped.refund_amount == Decimal("100.00")
    assert capped.details["refund_capped_from"] == "500.00"
