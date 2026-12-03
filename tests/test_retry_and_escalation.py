"""The retry loop and deferred scoring (Phase 2a).

`COMPLAINT_SYSTEM_DESIGN.md` §7 has specified this since the design was
written — "Rejected once → one more photo attempt", "Rejected twice → admin
review" — but none of it was wired: `attempt_count` was set to 1 at creation
and never incremented, and the conversation was marked COMPLETED on any
verdict, so a second rejection in one conversation was impossible.

The decision these tests exist to protect: **a non-final rejection writes no
trust penalty.** It records a zero-delta RETRY_OFFERED row instead, so the
append-only ledger stays complete while a claim still in progress moves
nobody's score. Without that, a customer whose first photo was poor but whose
claim was genuine would be charged −18 for being right.

`decision_engine.evaluate` is monkeypatched throughout. Real model output on a
synthetic photograph is not deterministic, and these tests are about the
*bookkeeping* around a verdict, not the verdict itself.
"""
from decimal import Decimal

import pytest

from backend.models.enums import ComplaintStatus, DecisionStatus, FraudEventType
from tests.conftest import CUSTOMER, build_delivered_order, login, photo_bytes


def _verdict(status: DecisionStatus, amount="0.00", fault="CUSTOMER"):
    """A Decision the engine would plausibly return."""
    from backend.services.decision_engine import Decision

    return Decision(
        status=status,
        refund_amount=Decimal(amount),
        explanation=f"Synthetic {status.value} for test.",
        confidence=0.91,
        fault=fault,
    )


@pytest.fixture
def forced_verdict(monkeypatch):
    """Pin decision_engine.evaluate to a verdict this test chooses."""
    from backend.services import decision_engine

    holder = {"decision": _verdict(DecisionStatus.REJECTED)}

    def fake_evaluate(*args, **kwargs):
        return holder["decision"]

    monkeypatch.setattr(decision_engine, "evaluate", fake_evaluate)
    return holder


def _file_complaint(db_session, order_id, seed):
    """First photo on a fresh complaint, via the service."""
    from backend.models.entities import User
    from backend.schemas.complaint import ComplaintCreate
    from backend.services import complaint_service

    user = db_session.query(User).filter(User.email == CUSTOMER[0]).one()
    return complaint_service.submit_and_process_complaint(
        db=db_session,
        customer_user=user,
        complaint_in=ComplaintCreate(
            order_id=order_id,
            category="QUANTITY_SHORTAGE",
            description="Two of the burgers are missing.",
        ),
        file_bytes=photo_bytes(seed=seed),
        original_filename="first.jpg",
    )


def _retry(db_session, complaint, seed, description=None):
    from backend.models.entities import User
    from backend.services import complaint_service

    user = db_session.query(User).filter(User.email == CUSTOMER[0]).one()
    return complaint_service.process_retry_photo(
        db=db_session,
        customer_user=user,
        complaint=complaint,
        file_bytes=photo_bytes(seed=seed),
        original_filename="second.jpg",
        description=description,
    )


def _ledger(db_session, complaint_id, event_type=None):
    from backend.models.entities import FraudEvent

    query = db_session.query(FraudEvent).filter(FraudEvent.complaint_id == complaint_id)
    if event_type is not None:
        query = query.filter(FraudEvent.event_type == event_type.value)
    return query.all()


def _customer_score(db_session):
    from backend.models.entities import CustomerProfile, User

    user = db_session.query(User).filter(User.email == CUSTOMER[0]).one()
    profile = db_session.query(CustomerProfile).filter(
        CustomerProfile.user_id == user.id
    ).one()
    db_session.refresh(profile)
    return Decimal(profile.fraud_score)


def test_a_first_rejection_offers_a_retry_and_moves_no_score(db_session, forced_verdict):
    """The core of the deferred-scoring decision."""
    order = build_delivered_order(seed=4101)
    before = _customer_score(db_session)

    complaint = _file_complaint(db_session, order["id"], seed=4101)

    assert complaint.status == ComplaintStatus.AWAITING_RETRY.value
    assert complaint.attempt_count == 1

    offered = _ledger(db_session, complaint.id, FraudEventType.RETRY_OFFERED)
    assert offered, "a non-final rejection must still leave a ledger row"
    assert all(Decimal(row.delta) == Decimal("0") for row in offered)

    assert not _ledger(db_session, complaint.id, FraudEventType.CLAIM_PROVEN_FALSE), (
        "a rejection that still offers a retry must not penalise the customer"
    )
    assert _customer_score(db_session) == before


def test_approved_on_retry_never_writes_a_claim_proven_false(db_session, forced_verdict):
    """A genuine claim whose first photo was poor costs the customer nothing.

    This is the test the whole deferred-scoring design exists for.
    """
    order = build_delivered_order(seed=4102)
    complaint = _file_complaint(db_session, order["id"], seed=4102)
    assert complaint.status == ComplaintStatus.AWAITING_RETRY.value

    forced_verdict["decision"] = _verdict(
        DecisionStatus.APPROVED, amount="120.00", fault="RESTAURANT"
    )
    complaint = _retry(db_session, complaint, seed=9102)

    assert complaint.status in (
        ComplaintStatus.RESOLVED.value, ComplaintStatus.APPROVED.value
    )
    assert complaint.attempt_count == 2
    assert not _ledger(db_session, complaint.id, FraudEventType.CLAIM_PROVEN_FALSE), (
        "the customer was right on the second photo and must not be penalised "
        "for the first"
    )


def test_a_second_rejection_is_terminal_and_penalises_exactly_once(
    db_session, forced_verdict
):
    """Two rejections settle the claim, with one penalty and not two."""
    order = build_delivered_order(seed=4103)
    complaint = _file_complaint(db_session, order["id"], seed=4103)
    complaint = _retry(db_session, complaint, seed=9103)

    assert complaint.attempt_count == 2
    assert complaint.status != ComplaintStatus.AWAITING_RETRY.value

    penalties = _ledger(db_session, complaint.id, FraudEventType.CLAIM_PROVEN_FALSE)
    customer_penalties = [p for p in penalties if p.subject_type == "CUSTOMER"]
    assert len(customer_penalties) == 1, (
        f"expected exactly one customer penalty, got {len(customer_penalties)}"
    )


def test_an_identical_photo_on_the_retry_is_still_refused(db_session, forced_verdict):
    """A retry must not be a way to resubmit until something passes.

    Duplicate detection matters more here than anywhere else: the retry exists
    for a *better* photo, not the same one again.
    """
    from backend.services import complaint_service

    order = build_delivered_order(seed=4104)
    complaint = _file_complaint(db_session, order["id"], seed=4104)
    assert complaint.status == ComplaintStatus.AWAITING_RETRY.value

    with pytest.raises(complaint_service.PhotoRejected):
        _retry(db_session, complaint, seed=4104)  # byte-identical to attempt 1


def test_a_retry_may_correct_the_description(db_session, forced_verdict):
    """The customer's own account of the problem can be clarified."""
    order = build_delivered_order(seed=4105)
    complaint = _file_complaint(db_session, order["id"], seed=4105)

    complaint = _retry(
        db_session, complaint, seed=9105,
        description="Actually it was the paneer tikka that was missing, not the burger.",
    )
    assert "paneer tikka" in complaint.description


def test_a_pending_retry_blocks_a_second_complaint_on_the_order(
    db_session, forced_verdict
):
    """AWAITING_RETRY is an open status, deliberately.

    Without that, a customer could abandon the retry and file a fresh
    complaint on the same order -- bypassing the two-attempt limit and
    splitting the evidence across two records.
    """
    from backend.services import complaint_service

    order = build_delivered_order(seed=4106)
    complaint = _file_complaint(db_session, order["id"], seed=4106)
    assert complaint.status == ComplaintStatus.AWAITING_RETRY.value

    order_row = complaint.order
    allowed, reason = complaint_service.complaint_eligibility(db_session, order_row)
    assert allowed is False
    assert complaint.complaint_number in reason


def test_the_attempt_limit_comes_from_admin_settings(db_session, forced_verdict):
    """max_retries_before_escalation was defined and read nowhere until now."""
    from backend.services import settings_service

    settings_service.set_setting(db_session, settings_service.MAX_RETRIES_BEFORE_ESCALATION, 1)
    try:
        order = build_delivered_order(seed=4107)
        complaint = _file_complaint(db_session, order["id"], seed=4107)
        assert complaint.status != ComplaintStatus.AWAITING_RETRY.value, (
            "with the limit at 1 the first rejection must be terminal"
        )
    finally:
        settings_service.set_setting(
            db_session, settings_service.MAX_RETRIES_BEFORE_ESCALATION, 2
        )
