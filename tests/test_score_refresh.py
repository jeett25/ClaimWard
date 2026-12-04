"""Periodic trust-score recovery (Phase 2b).

The decision under test: **decay toward 100, never a reset.** Setting everyone
back to 100 each interval makes the ledger gameable — offend, wait out the
interval, repeat — because although `fraud_events` survives, the *derived
score* is what gates decisions, so a reset is functionally amnesia.

Also pinned here: the refresh must not distort the admin's confirmed-fault
rate, and must not touch a subject who is mid-dispute.
"""
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from backend.models.enums import ComplaintStatus, FraudEventType, FraudSubjectType
from tests.conftest import CUSTOMER


@pytest.fixture
def profile(db_session):
    """The seeded customer's profile, restored to 100 afterwards."""
    from backend.models.entities import CustomerProfile, User

    user = db_session.query(User).filter(User.email == CUSTOMER[0]).one()
    row = db_session.query(CustomerProfile).filter(
        CustomerProfile.user_id == user.id
    ).one()
    yield row
    row.fraud_score = Decimal("100.00")
    db_session.commit()


def _clear_refresh_history(db_session, subject_id):
    """Drop prior PERIODIC_REFRESH rows so the interval check starts clean."""
    from backend.models.entities import FraudEvent

    db_session.query(FraudEvent).filter(
        FraudEvent.subject_id == subject_id,
        FraudEvent.event_type == FraudEventType.PERIODIC_REFRESH.value,
    ).delete()
    db_session.commit()


def _earn_recovery(db_session, subject_id):
    """Credit a clean order, so the refresh will consider this subject.

    Added 2026-12-03: a refresh now requires a `CLEAN_ORDER` more recent than
    the subject's last penalty, so that recovery rewards good behaviour rather
    than the passage of time. These tests set a score directly and would
    otherwise look like a subject that was penalised and did nothing since.
    """
    from backend.models.enums import FraudEventType, FraudSubjectType
    from backend.services import fraud_score_service

    fraud_score_service.record_event(
        db=db_session,
        subject_type=FraudSubjectType.CUSTOMER.value,
        subject_id=subject_id,
        event_type=FraudEventType.CLEAN_ORDER,
        reason="Delivered with no complaint (test fixture).",
        # Zero delta: this fixture is about *eligibility*, and a real +1 would
        # shift the exact scores these tests assert on.
        delta_override=Decimal("0"),
        commit=True,
    )


def _close_open_complaints(db_session, customer_id):
    """A mid-dispute subject is skipped, so clear that for the other tests."""
    from backend.models.entities import Complaint

    db_session.query(Complaint).filter(
        Complaint.customer_id == customer_id,
        Complaint.status.in_([
            ComplaintStatus.ESCALATED.value, ComplaintStatus.MANUAL_REVIEW.value,
        ]),
    ).update({Complaint.status: ComplaintStatus.RESOLVED.value})
    db_session.commit()


def _refresh_rows(db_session, subject_id):
    from backend.models.entities import FraudEvent

    return (
        db_session.query(FraudEvent)
        .filter(
            FraudEvent.subject_id == subject_id,
            FraudEvent.event_type == FraudEventType.PERIODIC_REFRESH.value,
        )
        .all()
    )


def test_a_score_moves_toward_100_and_is_not_reset_to_it(db_session, profile):
    """46 + 15 = 61. Not 100.

    The whole design decision in one assertion: a repeat offender cannot
    outrun fresh penalties by waiting.
    """
    from backend.services import score_refresh_service

    _clear_refresh_history(db_session, profile.id)
    _close_open_complaints(db_session, profile.id)
    _earn_recovery(db_session, profile.id)
    profile.fraud_score = Decimal("46.00")
    db_session.commit()

    score_refresh_service.apply_refresh(db_session)
    db_session.refresh(profile)

    assert Decimal(profile.fraud_score) == Decimal("61.00"), (
        "a refresh must move the score one step, not reset it to 100"
    )


def test_the_last_step_lands_exactly_on_100(db_session, profile):
    """Clamped, so 95 + 15 is 100 and not 110."""
    from backend.services import score_refresh_service

    _clear_refresh_history(db_session, profile.id)
    _close_open_complaints(db_session, profile.id)
    _earn_recovery(db_session, profile.id)
    profile.fraud_score = Decimal("95.00")
    db_session.commit()

    score_refresh_service.apply_refresh(db_session)
    db_session.refresh(profile)

    assert Decimal(profile.fraud_score) == Decimal("100.00")
    rows = _refresh_rows(db_session, profile.id)
    assert Decimal(rows[-1].delta) == Decimal("5.00"), (
        "the delta must be the clamped distance, not the full step"
    )


def test_a_healthy_subject_gets_no_row_at_all(db_session, profile):
    """A ledger full of zero-delta refreshes buries the rows that matter."""
    from backend.services import score_refresh_service

    _clear_refresh_history(db_session, profile.id)
    profile.fraud_score = Decimal("100.00")
    db_session.commit()

    score_refresh_service.apply_refresh(db_session)

    assert _refresh_rows(db_session, profile.id) == []


def test_every_refresh_leaves_an_auditable_row(db_session, profile):
    """A score that moved with no ledger row is a score nobody can explain."""
    from backend.services import score_refresh_service

    _clear_refresh_history(db_session, profile.id)
    _close_open_complaints(db_session, profile.id)
    _earn_recovery(db_session, profile.id)
    profile.fraud_score = Decimal("40.00")
    db_session.commit()

    score_refresh_service.apply_refresh(db_session)

    rows = _refresh_rows(db_session, profile.id)
    assert len(rows) == 1
    row = rows[0]
    assert Decimal(row.score_before) == Decimal("40.00")
    assert Decimal(row.score_after) == Decimal("55.00")
    assert Decimal(row.delta) == Decimal("15.00")
    assert "toward 100" in row.reason


def test_running_twice_inside_the_interval_is_a_no_op(db_session, profile):
    """Which is what makes an at-least-once scheduler safe to point at this."""
    from backend.services import score_refresh_service

    _clear_refresh_history(db_session, profile.id)
    _close_open_complaints(db_session, profile.id)
    _earn_recovery(db_session, profile.id)
    profile.fraud_score = Decimal("50.00")
    db_session.commit()

    first = score_refresh_service.apply_refresh(db_session)
    assert first.refreshed >= 1

    second = score_refresh_service.apply_refresh(db_session)
    assert second.refreshed == 0, "a second run inside the interval must change nothing"
    assert second.skipped_too_soon >= 1

    db_session.refresh(profile)
    assert Decimal(profile.fraud_score) == Decimal("65.00"), "one step, not two"


def test_the_next_interval_does_refresh_again(db_session, profile):
    """Recovery continues across intervals: 50 -> 65 -> 80."""
    from backend.services import score_refresh_service

    _clear_refresh_history(db_session, profile.id)
    _close_open_complaints(db_session, profile.id)
    _earn_recovery(db_session, profile.id)
    profile.fraud_score = Decimal("50.00")
    db_session.commit()

    score_refresh_service.apply_refresh(db_session)
    # Wind the clock instead of waiting 90 days.
    later = datetime.utcnow() + timedelta(days=91)
    score_refresh_service.apply_refresh(db_session, now=later)

    db_session.refresh(profile)
    assert Decimal(profile.fraud_score) == Decimal("80.00")


def test_a_subject_mid_dispute_is_skipped(db_session, profile):
    """Refreshing someone under review moves the number a reviewer is reading.

    It could also lift them out of the band that caused the escalation while
    the escalation is still open.
    """
    from backend.models.entities import Complaint
    from backend.services import score_refresh_service

    _clear_refresh_history(db_session, profile.id)

    # Own its fixture rather than borrowing whatever another test left behind.
    from backend.models.entities import Order
    from backend.services.complaint_service import generate_complaint_number

    order = db_session.query(Order).filter(Order.customer_id == profile.id).first()
    if order is None:
        from tests.conftest import build_delivered_order

        built = build_delivered_order(seed=7301)
        order = db_session.query(Order).filter(Order.id == built["id"]).one()

    open_case = Complaint(
        complaint_number=generate_complaint_number(),
        order_id=order.id,
        customer_id=profile.id,
        category="QUANTITY_SHORTAGE",
        description="Escalated, so this customer is mid-dispute.",
        status=ComplaintStatus.ESCALATED.value,
        attempt_count=2,
    )
    db_session.add(open_case)
    db_session.commit()

    # Set the score *after* the setup: build_delivered_order writes a
    # CLEAN_ORDER event worth +1 to the customer, which would otherwise look
    # like a refresh in the assertion below.
    profile.fraud_score = Decimal("42.00")
    db_session.commit()

    try:
        outcome = score_refresh_service.apply_refresh(db_session)
        db_session.refresh(profile)
        assert Decimal(profile.fraud_score) == Decimal("42.00"), "must not move"
        assert outcome.skipped_open_case >= 1
    finally:
        db_session.delete(open_case)
        db_session.commit()


def test_a_dry_run_writes_nothing(db_session, profile):
    from backend.services import score_refresh_service

    _clear_refresh_history(db_session, profile.id)
    _close_open_complaints(db_session, profile.id)
    _earn_recovery(db_session, profile.id)
    profile.fraud_score = Decimal("55.00")
    db_session.commit()

    outcome = score_refresh_service.apply_refresh(db_session, dry_run=True)
    assert outcome.refreshed >= 1
    assert outcome.details, "a dry run should still report what it would do"

    db_session.refresh(profile)
    assert Decimal(profile.fraud_score) == Decimal("55.00")
    assert _refresh_rows(db_session, profile.id) == []


def test_a_refresh_does_not_flatter_the_confirmed_fault_rate(db_session, profile):
    """A refresh must never blind a reviewer to real history.

    `confirmed_faults` is counted from the full ledger and `orders` from the
    order table, so neither depends on the cached score -- asserted here
    because it is the property that makes a recovering score safe to show an
    admin beside the fault rate.
    """
    from backend.services import fraud_score_service, score_refresh_service

    _clear_refresh_history(db_session, profile.id)
    _close_open_complaints(db_session, profile.id)
    _earn_recovery(db_session, profile.id)
    profile.fraud_score = Decimal("48.00")
    db_session.commit()

    before = fraud_score_service.summarise(
        db_session, FraudSubjectType.CUSTOMER.value, profile.id
    )
    score_refresh_service.apply_refresh(db_session)
    after = fraud_score_service.summarise(
        db_session, FraudSubjectType.CUSTOMER.value, profile.id
    )

    assert after.score > before.score, "the score should have recovered"
    assert after.confirmed_faults == before.confirmed_faults
    assert after.fault_rate_per_100 == before.fault_rate_per_100


def test_last_refreshed_at_comes_from_the_ledger(db_session, profile):
    """Derived, not stored -- which is why this needed no extra column."""
    from backend.services import score_refresh_service

    _clear_refresh_history(db_session, profile.id)
    _close_open_complaints(db_session, profile.id)
    _earn_recovery(db_session, profile.id)
    profile.fraud_score = Decimal("60.00")
    db_session.commit()

    assert score_refresh_service.last_refreshed_at(
        db_session, FraudSubjectType.CUSTOMER.value, profile.id
    ) is None

    score_refresh_service.apply_refresh(db_session)

    assert score_refresh_service.last_refreshed_at(
        db_session, FraudSubjectType.CUSTOMER.value, profile.id
    ) is not None
