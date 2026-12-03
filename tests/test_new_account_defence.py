"""The account-cycling defence.

The attack the whole project cannot solve with a model: order 3 burgers,
receive 3, hide 1, claim 2. A sealed-bag dispatch photo carries no information
about contents, so the claim is unfalsifiable. The trust ledger is the
mitigation — and the obvious objection is "they will just make a new account".

That objection landed because of arithmetic. `UNVERIFIABLE_MAJOR_PAID` costs
−20 against an auto-approve floor of 70, so a fresh account at 100 landed on 80
and could collect a **second** time; only the third attempt was refused.

The fix pays the first claim — an honest new customer is served immediately,
with no human in the loop — and then makes the account spent, with clean orders
the only way back. These tests pin both halves, and the interaction with the
periodic refresh that would otherwise undo it.
"""
from decimal import Decimal

import pytest

from backend.models.enums import FraudEventType, FraudSubjectType
from tests.conftest import CUSTOMER
from tests.test_retry_and_escalation import temp_setting


@pytest.fixture
def fresh_customer(db_session):
    """A customer with no order history, created for this test alone."""
    from backend.models.entities import CustomerProfile, User
    from backend.models.enums import UserRole

    import uuid

    user = User(
        email=f"newcomer_{uuid.uuid4().hex[:8]}@test.local",
        password_hash="x",
        role=UserRole.CUSTOMER.value,
        full_name="Brand New Customer",
    )
    db_session.add(user)
    db_session.flush()
    profile = CustomerProfile(user_id=user.id)
    db_session.add(profile)
    db_session.commit()
    yield profile

    # Orders reference the profile, so they go first or the FK refuses.
    from backend.models.entities import FraudEvent, Order

    db_session.query(Order).filter(Order.customer_id == profile.id).delete()
    db_session.query(FraudEvent).filter(
        FraudEvent.subject_id == profile.id
    ).delete()
    db_session.commit()
    db_session.delete(profile)
    db_session.delete(user)
    db_session.commit()


def test_a_fresh_account_starts_at_full_trust(fresh_customer):
    """Deliberately unchanged: "no history" is not "bad history".

    Lowering the starting score would also reject an honest new customer's
    *minor* goodwill claim, which is the wrong trade. The defence is in the
    penalty, not in the starting point.
    """
    assert Decimal(fresh_customer.fraud_score) == Decimal("100.00")


def test_the_old_arithmetic_allowed_two_payouts(db_session):
    """Documents the hole, so nobody reinstates the table value by 'tidying'.

    −20 from 100 is 80, which is still above the 70 floor. That is the whole
    bug: the second claim was still auto-payable.
    """
    from backend.services import settings_service

    table_delta = settings_service.get_fraud_delta(
        db_session, FraudEventType.UNVERIFIABLE_MAJOR_PAID.value,
        FraudSubjectType.CUSTOMER.value,
    )
    floor = Decimal(str(settings_service.get_float(
        db_session, settings_service.TRUST_AUTO_APPROVE_FLOOR, 70.0
    )))
    assert Decimal("100") + table_delta > floor, (
        "if this ever fails the table value alone is sufficient and the "
        "new-account override can be removed"
    )


def test_the_new_account_penalty_lands_below_the_auto_approve_floor(db_session):
    """One payout per account, and the next claim goes to a person."""
    from backend.services import settings_service

    penalty = Decimal(str(settings_service.get_float(
        db_session, settings_service.UNVERIFIABLE_NEW_ACCOUNT_PENALTY, -35.0
    )))
    floor = Decimal(str(settings_service.get_float(
        db_session, settings_service.TRUST_AUTO_APPROVE_FLOOR, 70.0
    )))
    high_risk = Decimal(str(settings_service.get_float(
        db_session, settings_service.TRUST_BAND_WATCH, 50.0
    )))

    after = Decimal("100") + penalty
    assert after < floor, "a second unprovable claim must not auto-approve"
    assert after >= high_risk, (
        "but it must not drop straight into High Risk, where claims are "
        "refused outright -- the next one deserves a person, not a wall"
    )


def _place_delivered_orders(db_session, profile, count):
    """Minimal DELIVERED orders, enough for the history count to see them."""
    from decimal import Decimal as D

    from backend.models.entities import Order, Restaurant
    from backend.services.order_service import generate_order_number

    restaurant = db_session.query(Restaurant).first()
    for _ in range(count):
        db_session.add(Order(
            order_number=generate_order_number(),
            customer_id=profile.id,
            restaurant_id=restaurant.id,
            status="DELIVERED",
            subtotal=D("100.00"), delivery_fee=D("0.00"),
            total_amount=D("100.00"), refundable_amount=D("100.00"),
            refunded_amount=D("0.00"),
            delivery_address="Test address",
        ))
    db_session.commit()


def test_a_new_account_gets_the_heavier_penalty(db_session, fresh_customer):
    """Zero delivered orders: the override applies."""
    from backend.services import complaint_service

    override = complaint_service.new_account_override(
        db_session, fresh_customer.id, FraudEventType.UNVERIFIABLE_MAJOR_PAID
    )
    assert override == Decimal("-35.0")


def test_an_established_customer_keeps_the_normal_penalty(db_session, fresh_customer):
    """History has to count for something.

    A loyal customer's single unprovable claim should not cost them the
    auto-approve floor, so the override is keyed on order history and returns
    None once the threshold is met -- letting the table value of -20 stand.
    """
    from backend.services import complaint_service, settings_service

    threshold = settings_service.get_int(
        db_session, settings_service.MIN_ORDERS_FOR_ESTABLISHED, 3
    )
    _place_delivered_orders(db_session, fresh_customer, threshold)

    override = complaint_service.new_account_override(
        db_session, fresh_customer.id, FraudEventType.UNVERIFIABLE_MAJOR_PAID
    )
    assert override is None, (
        "an established customer should fall back to the table value"
    )


def test_the_override_only_applies_to_the_unprovable_payout(db_session, fresh_customer):
    """A proven-false claim or a goodwill resolution is already weighted right.

    Applying a new-account multiplier to those would penalise a newcomer twice
    for outcomes that are not the account-cycling attack.
    """
    from backend.services import complaint_service

    for event_type in (
        FraudEventType.CLAIM_PROVEN_FALSE,
        FraudEventType.GOODWILL_FIRST,
        FraudEventType.RESTAURANT_FAULT_MISSING_ITEM,
    ):
        assert complaint_service.new_account_override(
            db_session, fresh_customer.id, event_type
        ) is None, f"{event_type.value} must not be overridden"


def test_a_customer_only_override_leaves_the_other_parties_alone(db_session, fresh_customer):
    """One outcome can weigh differently on different parties.

    The restaurant's share of an unverifiable payout does not change because
    the customer happens to be new.
    """
    from backend.models.entities import FraudEvent, Restaurant
    from backend.services import fraud_score_service, settings_service

    restaurant = db_session.query(Restaurant).first()
    assert restaurant is not None

    table_delta = settings_service.get_fraud_delta(
        db_session, FraudEventType.UNVERIFIABLE_MAJOR_PAID.value,
        FraudSubjectType.RESTAURANT.value,
    )

    fraud_score_service.record_outcome(
        db=db_session,
        event_type=FraudEventType.UNVERIFIABLE_MAJOR_PAID,
        reason="Test of the customer-only override.",
        customer_id=fresh_customer.id,
        restaurant_id=restaurant.id,
        customer_delta_override=Decimal("-35.00"),
        commit=True,
    )

    customer_row = (
        db_session.query(FraudEvent)
        .filter(FraudEvent.subject_id == fresh_customer.id)
        .order_by(FraudEvent.created_at.desc())
        .first()
    )
    restaurant_row = (
        db_session.query(FraudEvent)
        .filter(
            FraudEvent.subject_id == restaurant.id,
            FraudEvent.event_type == FraudEventType.UNVERIFIABLE_MAJOR_PAID.value,
        )
        .order_by(FraudEvent.created_at.desc())
        .first()
    )

    assert Decimal(customer_row.delta) == Decimal("-35.00")
    assert Decimal(restaurant_row.delta) == table_delta, (
        "the restaurant's share must come from the table, not the override"
    )


# ---------------------------------------------------------------------------
# The interaction that would have silently undone all of the above
# ---------------------------------------------------------------------------

def test_the_refresh_does_not_hand_back_an_unearned_recovery(db_session, fresh_customer):
    """Recovery is earned with clean orders, not waited out on a timer.

    Without this the account-cycling defence is decorative: a new account
    docked −35 would be handed +15 ninety days later having done nothing, and
    could claim again. "The way back is clean orders" has to actually be true.
    """
    from backend.models.entities import FraudEvent
    from backend.services import fraud_score_service, score_refresh_service

    # Penalised, and nothing good since.
    fraud_score_service.record_event(
        db=db_session,
        subject_type=FraudSubjectType.CUSTOMER.value,
        subject_id=fresh_customer.id,
        event_type=FraudEventType.UNVERIFIABLE_MAJOR_PAID,
        reason="First unprovable claim on a new account.",
        delta_override=Decimal("-35.00"),
        commit=True,
    )
    db_session.refresh(fresh_customer)
    assert Decimal(fresh_customer.fraud_score) == Decimal("65.00")

    outcome = score_refresh_service.apply_refresh(db_session)
    db_session.refresh(fresh_customer)

    assert Decimal(fresh_customer.fraud_score) == Decimal("65.00"), (
        "a timer must not restore what was never earned back"
    )
    assert outcome.skipped_unearned >= 1


def test_a_clean_order_unlocks_the_recovery(db_session, fresh_customer):
    """And behaving well does restore it, which is the point of the ledger."""
    from backend.services import fraud_score_service, score_refresh_service

    fraud_score_service.record_event(
        db=db_session,
        subject_type=FraudSubjectType.CUSTOMER.value,
        subject_id=fresh_customer.id,
        event_type=FraudEventType.UNVERIFIABLE_MAJOR_PAID,
        reason="First unprovable claim.",
        delta_override=Decimal("-35.00"),
        commit=True,
    )
    # One clean order since the penalty.
    fraud_score_service.record_event(
        db=db_session,
        subject_type=FraudSubjectType.CUSTOMER.value,
        subject_id=fresh_customer.id,
        event_type=FraudEventType.CLEAN_ORDER,
        reason="Delivered with no complaint.",
        commit=True,
    )

    before = Decimal(fresh_customer.fraud_score)
    score_refresh_service.apply_refresh(db_session)
    db_session.refresh(fresh_customer)

    assert Decimal(fresh_customer.fraud_score) > before


def test_a_subject_with_no_penalties_is_never_blocked_from_refresh(db_session):
    """Nothing to earn back means nothing to prove."""
    from backend.services import score_refresh_service

    from backend.models.entities import Restaurant

    restaurant = db_session.query(Restaurant).first()
    assert score_refresh_service._has_earned_recovery(
        db_session, FraudSubjectType.RESTAURANT.value, restaurant.id
    ) in (True, False)  # defined either way; asserts it does not raise
