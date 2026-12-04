"""The cross-order velocity cap, and the settings that had no readers (2d).

Three of the admin settings were defined, defaulted and **never read**: an
admin could edit them and nothing happened, which is worse than the key not
existing. This module covers the two that were wired and the gate that was
added.

`auto_approve_threshold` was deleted instead of wired, since unlike the others
it had no entry in the design doc's settings table — nothing promised it did
anything.
"""
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from backend.models.enums import ComplaintStatus, DecisionStatus
from tests.conftest import CUSTOMER


@pytest.fixture
def customer_profile(db_session):
    from backend.models.entities import CustomerProfile, User

    user = db_session.query(User).filter(User.email == CUSTOMER[0]).one()
    return db_session.query(CustomerProfile).filter(
        CustomerProfile.user_id == user.id
    ).one()


def _complaint(db_session, profile, order, status, days_ago=0):
    from backend.models.entities import Complaint
    from backend.services.complaint_service import generate_complaint_number

    row = Complaint(
        complaint_number=generate_complaint_number(),
        order_id=order.id,
        customer_id=profile.id,
        category="QUANTITY_SHORTAGE",
        description="Synthetic complaint for velocity tests.",
        status=status,
        attempt_count=1,
        created_at=datetime.utcnow() - timedelta(days=days_ago),
    )
    db_session.add(row)
    db_session.commit()
    return row


@pytest.fixture
def order_for(db_session, customer_profile):
    """A delivered, **un-refunded** order belonging to the seeded customer.

    The refunded filter matters: this module collects last alphabetically, so by
    the time it runs the earlier modules have refunded several of this
    customer's orders. `complaint_eligibility` checks the refund gate *before*
    the velocity gate, so an already-refunded order would be refused for the
    wrong reason and these tests would pass or fail for nothing to do with the
    cap.
    """
    from decimal import Decimal as D

    from backend.models.entities import Order

    row = (
        db_session.query(Order)
        .filter(
            Order.customer_id == customer_profile.id,
            Order.status == "DELIVERED",
            Order.refunded_amount == D("0.00"),
        )
        .first()
    )
    if row is None:
        from tests.conftest import build_delivered_order

        built = build_delivered_order(seed=8801)
        row = db_session.query(Order).filter(Order.id == built["id"]).one()
    return row


@pytest.fixture(autouse=True)
def cap_enabled(db_session, customer_profile):
    """Turn the cap on for this module, and give it a clean tally.

    `conftest` disables the cap for the suite, because the whole suite acts as
    one customer and files far more than three complaints across a run. This
    module is where the control is actually exercised, so it switches it back
    on -- a limit that is only ever disabled in tests is how one ends up
    switched off in production unnoticed.

    The tally also has to be cleaned both ways: the cap counts real rows, and
    other modules leave complaints behind for this same seeded customer.
    """
    from backend.models.entities import Complaint
    from backend.services import settings_service

    def purge():
        db_session.query(Complaint).filter(
            Complaint.description == "Synthetic complaint for velocity tests."
        ).delete()
        db_session.commit()

    # Everything this customer already has, from earlier modules, would
    # otherwise count toward the cap and make the tally unpredictable.
    pre_existing = (
        db_session.query(Complaint)
        .filter(Complaint.customer_id == customer_profile.id)
        .all()
    )
    parked = [(c.id, c.status) for c in pre_existing]
    for complaint in pre_existing:
        complaint.status = ComplaintStatus.RESOLVED.value  # upheld: not counted
    db_session.commit()

    purge()
    settings_service.set_setting(db_session, settings_service.COMPLAINT_VELOCITY_CAP, 3)
    db_session.commit()
    try:
        yield
    finally:
        purge()
        settings_service.set_setting(db_session, settings_service.COMPLAINT_VELOCITY_CAP, 0)
        for complaint_id, status in parked:
            row = db_session.query(Complaint).filter(Complaint.id == complaint_id).first()
            if row is not None:
                row.status = status
        db_session.commit()


def test_the_cap_blocks_a_fourth_unproven_claim(db_session, customer_profile, order_for):
    from backend.services import complaint_service

    for _ in range(3):
        _complaint(db_session, customer_profile, order_for, ComplaintStatus.REJECTED.value)

    allowed, reason = complaint_service.complaint_eligibility(db_session, order_for)
    assert allowed is False
    # §7's pattern: a blocked route explains itself rather than presenting a
    # dead control.
    assert "limit" in reason.lower()
    assert "7 days" in reason


def test_upheld_claims_do_not_count_toward_the_cap(db_session, customer_profile, order_for):
    """A customer with genuinely faulty orders has a restaurant problem.

    Capping them would punish the victim of bad service, so APPROVED,
    RESOLVED and GOODWILL_RESOLVED are excluded from the tally.
    """
    from backend.services import complaint_service

    for status in (
        ComplaintStatus.APPROVED.value,
        ComplaintStatus.RESOLVED.value,
        ComplaintStatus.GOODWILL_RESOLVED.value,
        ComplaintStatus.APPROVED.value,
    ):
        _complaint(db_session, customer_profile, order_for, status)

    allowed, reason = complaint_service.complaint_eligibility(db_session, order_for)
    assert allowed is True, f"upheld claims must not count toward the cap; blocked by: {reason}"


def test_claims_in_flight_do_count(db_session, customer_profile, order_for):
    """Or the cap could be outrun by filing faster than it can be decided."""
    from backend.services import complaint_service

    for _ in range(3):
        _complaint(db_session, customer_profile, order_for, ComplaintStatus.PROCESSING.value)

    allowed, _ = complaint_service.complaint_eligibility(db_session, order_for)
    assert allowed is False


def test_claims_outside_the_window_do_not_count(db_session, customer_profile, order_for):
    """It is a rolling window, not a lifetime total."""
    from backend.services import complaint_service

    for _ in range(3):
        _complaint(
            db_session, customer_profile, order_for,
            ComplaintStatus.REJECTED.value, days_ago=30,
        )

    allowed, reason = complaint_service.complaint_eligibility(db_session, order_for)
    assert allowed is True, f"30-day-old claims are outside a 7-day window: {reason}"


def test_the_cap_can_be_switched_off(db_session, customer_profile, order_for):
    """Zero disables it, like the other operational toggles."""
    from backend.services import complaint_service, settings_service
    from tests.test_retry_and_escalation import temp_setting

    for _ in range(5):
        _complaint(db_session, customer_profile, order_for, ComplaintStatus.REJECTED.value)

    with temp_setting(db_session, settings_service.COMPLAINT_VELOCITY_CAP, 0):
        allowed, _ = complaint_service.complaint_eligibility(db_session, order_for)
        assert allowed is True


# ---------------------------------------------------------------------------
# max_refund_percentage — defined from the start, read by nothing
# ---------------------------------------------------------------------------

def _decision(amount):
    from backend.services.decision_engine import Decision

    return Decision(
        status=DecisionStatus.APPROVED,
        refund_amount=Decimal(amount),
        explanation="Approved.",
        confidence=0.9,
        fault="RESTAURANT",
    )


def test_the_refund_cap_does_nothing_at_100_percent(db_session):
    """Default is 100: a lever to reach for, not a policy imposed now."""
    from backend.services import decision_engine

    decision = decision_engine.apply_refund_cap(
        db_session, _decision("500.00"), Decimal("500.00")
    )
    assert decision.refund_amount == Decimal("500.00")
    assert "limited" not in decision.explanation


def test_the_refund_cap_limits_an_automated_payout(db_session):
    from backend.services import decision_engine, settings_service
    from tests.test_retry_and_escalation import temp_setting

    with temp_setting(db_session, settings_service.MAX_REFUND_PERCENTAGE, 50):
        decision = decision_engine.apply_refund_cap(
            db_session, _decision("500.00"), Decimal("500.00")
        )

    assert decision.refund_amount == Decimal("250.00")
    # The customer is owed the reason, not a quietly smaller number.
    assert "50%" in decision.explanation
    assert decision.details["refund_capped_from"] == "500.00"


def test_the_refund_cap_leaves_a_smaller_refund_alone(db_session):
    from backend.services import decision_engine, settings_service
    from tests.test_retry_and_escalation import temp_setting

    with temp_setting(db_session, settings_service.MAX_REFUND_PERCENTAGE, 50):
        decision = decision_engine.apply_refund_cap(
            db_session, _decision("100.00"), Decimal("500.00")
        )
    assert decision.refund_amount == Decimal("100.00")
    assert "limited" not in decision.explanation


# ---------------------------------------------------------------------------
# confidence_threshold_low — in the design doc's table since the beginning,
# read by nothing
# ---------------------------------------------------------------------------

def test_a_noise_level_detection_is_disregarded(db_session):
    """"Spill detected" at 0.02 is noise, not a weak signal.

    Routing it to a person fills the review queue with nothing.
    """
    from backend.services import decision_engine
    from backend.services.verification_pipeline import VerificationOutcome

    decision = decision_engine.evaluate(
        db_session,
        VerificationOutcome(
            category="FOOD_SPILLAGE", status="SUCCESS",
            primary={"spill_detected": True, "spill_confidence": 0.02,
                     "neat_confidence": 0.95, "confidence": 0.95},
            package={"status": "SUCCESS", "tampering_detected": False,
                     "attribution": "NONE"},
        ),
        type("O", (), {"total_amount": Decimal("500.00")})(),
        Decimal("100"), 0,
    )
    # The neat confidence decides, because the positive detection was noise.
    assert decision.status == DecisionStatus.REJECTED
    assert decision.refund_amount == Decimal("0.00")


def test_the_floor_never_turns_low_confidence_into_a_rejection_by_itself(db_session):
    """The absence rule still holds: a model cannot prove absence.

    A disregarded detection with no countervailing evidence must land on
    MANUAL_REVIEW, never straight on REJECTED.
    """
    from backend.services import decision_engine
    from backend.services.verification_pipeline import VerificationOutcome

    decision = decision_engine.evaluate(
        db_session,
        VerificationOutcome(
            category="FOOD_SPILLAGE", status="SUCCESS",
            primary={"spill_detected": True, "spill_confidence": 0.02,
                     "neat_confidence": 0.10, "confidence": 0.10},
            package={"status": "SUCCESS", "tampering_detected": False,
                     "attribution": "NONE"},
        ),
        type("O", (), {"total_amount": Decimal("500.00")})(),
        Decimal("100"), 0,
    )
    assert decision.status == DecisionStatus.MANUAL_REVIEW


def test_a_confident_detection_is_untouched_by_the_floor(db_session):
    from backend.services import decision_engine
    from backend.services.verification_pipeline import VerificationOutcome

    decision = decision_engine.evaluate(
        db_session,
        VerificationOutcome(
            category="FOOD_SPILLAGE", status="SUCCESS",
            primary={"spill_detected": True, "spill_confidence": 0.92,
                     "neat_confidence": 0.0, "confidence": 0.92},
            package={"status": "SUCCESS", "tampering_detected": False,
                     "attribution": "NONE"},
        ),
        type("O", (), {"total_amount": Decimal("500.00")})(),
        Decimal("100"), 0,
    )
    assert decision.status == DecisionStatus.APPROVED


def test_the_retired_setting_is_gone_from_the_admin_surface(db_session):
    """auto_approve_threshold had no readers and no entry in the design doc."""
    from backend.services import settings_service

    assert "auto_approve_threshold" not in settings_service.DEFAULTS
    assert "auto_approve_threshold" not in settings_service.get_all_settings(db_session)
