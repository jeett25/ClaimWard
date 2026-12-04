"""Trust scoring for customers, delivery partners and restaurants.

An append-only ledger (`fraud_events`) is the record; the `fraud_score` column
on each profile is a cache derived from it. Every complaint writes **one row
per party whatever the outcome**, including zero and positive deltas, so the
history has no gaps and a score can always be explained by the rows behind it.

Three rules this module enforces:

* Deltas come from the fixed matrix in settings_service only. No model
  confidence, no LLM output and no heuristic ever feeds the arithmetic.
* Nothing is penalised for an unverifiable or unreadable claim. Points are only
  lost when something was actually established.
* Only an admin can move a score outside the rules, and that writes a
  MANUAL_ADJUSTMENT row with a mandatory reason.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from backend.models.entities import (
    CustomerProfile, DeliveryPartnerProfile, FraudEvent, Order, Restaurant,
)
from backend.models.enums import FraudEventType, FraudSubjectType, TrustBand
from backend.services import settings_service

logger = logging.getLogger(__name__)

MIN_SCORE = Decimal("0.00")
MAX_SCORE = Decimal("100.00")

_SUBJECT_MODELS = {
    FraudSubjectType.CUSTOMER.value: CustomerProfile,
    FraudSubjectType.DELIVERY_PARTNER.value: DeliveryPartnerProfile,
    FraudSubjectType.RESTAURANT.value: Restaurant,
}


@dataclass
class TrustSummary:
    subject_type: str
    subject_id: str
    name: str
    score: Decimal
    band: TrustBand
    event_count: int
    recent_events: List[Dict[str, object]]
    orders: int = 0
    confirmed_faults: int = 0

    @property
    def fault_rate_per_100(self) -> float:
        """Faults per 100 orders -- volume-independent, unlike the raw score.

        A 500-order kitchen and a 50-order kitchen cannot be compared on
        penalties alone; this is the honest number to put next to the score.
        """
        if not self.orders:
            return 0.0
        return round(self.confirmed_faults * 100.0 / self.orders, 2)


def _subject(db: Session, subject_type: str, subject_id: str):
    model = _SUBJECT_MODELS.get(subject_type)
    if model is None:
        raise ValueError(f"Unknown trust subject type: {subject_type}")
    return db.query(model).filter(model.id == subject_id).first()


def _clamp(score: Decimal) -> Decimal:
    return max(MIN_SCORE, min(MAX_SCORE, score))


def current_score(db: Session, subject_type: str, subject_id: str) -> Decimal:
    subject = _subject(db, subject_type, subject_id)
    if subject is None:
        return MAX_SCORE
    return Decimal(subject.fraud_score)


def record_event(
    db: Session,
    subject_type: str,
    subject_id: str,
    event_type: FraudEventType,
    reason: str,
    complaint_id: Optional[str] = None,
    order_id: Optional[str] = None,
    delta_override: Optional[Decimal] = None,
    actor_user_id: Optional[str] = None,
    commit: bool = False,
) -> Optional[FraudEvent]:
    """Append one ledger row and move the cached score. Caller commits."""
    subject = _subject(db, subject_type, subject_id)
    if subject is None:
        logger.warning("Trust event for unknown %s %s", subject_type, subject_id)
        return None

    delta = (
        delta_override
        if delta_override is not None
        else settings_service.get_fraud_delta(db, event_type.value, subject_type)
    )

    before = Decimal(subject.fraud_score)
    after = _clamp(before + Decimal(delta))

    event = FraudEvent(
        subject_type=subject_type,
        subject_id=subject_id,
        event_type=event_type.value,
        delta=Decimal(delta),
        score_before=before,
        score_after=after,
        reason=reason[:500],
        complaint_id=complaint_id,
        order_id=order_id,
        adjusted_by_user_id=actor_user_id,
    )
    db.add(event)
    subject.fraud_score = after

    if commit:
        db.commit()
    else:
        db.flush()

    return event


def record_outcome(
    db: Session,
    event_type: FraudEventType,
    reason: str,
    customer_id: Optional[str] = None,
    delivery_partner_id: Optional[str] = None,
    restaurant_id: Optional[str] = None,
    complaint_id: Optional[str] = None,
    order_id: Optional[str] = None,
    commit: bool = False,
    customer_delta_override: Optional[Decimal] = None,
) -> List[FraudEvent]:
    """Write the three rows for one outcome: customer, courier, restaurant.

    All three are written even when a delta is zero. A ledger with gaps cannot
    be used to explain a score.

    `customer_delta_override` replaces the customer's delta only, leaving the
    courier's and restaurant's at their table values. One outcome can weigh
    differently on one party than on another -- an unverifiable payout to a
    brand-new account costs that account more than the same payout costs an
    established one, while the restaurant's share of it does not change.
    """
    pairs = (
        (FraudSubjectType.CUSTOMER.value, customer_id),
        (FraudSubjectType.DELIVERY_PARTNER.value, delivery_partner_id),
        (FraudSubjectType.RESTAURANT.value, restaurant_id),
    )

    events = []
    for subject_type, subject_id in pairs:
        if not subject_id:
            continue
        override = (
            customer_delta_override
            if subject_type == FraudSubjectType.CUSTOMER.value
            else None
        )
        event = record_event(
            db=db,
            subject_type=subject_type,
            subject_id=subject_id,
            event_type=event_type,
            reason=reason,
            complaint_id=complaint_id,
            order_id=order_id,
            delta_override=override,
        )
        if event is not None:
            events.append(event)

    if commit:
        db.commit()

    return events


def record_clean_order(db: Session, order: Order, commit: bool = False) -> List[FraudEvent]:
    """Credit a delivery that completed without a complaint.

    Written at delivery rather than after a waiting period: if a complaint
    later succeeds, that complaint's own negative event corrects the balance.
    Self-correcting, and no deferred job to run.
    """
    return record_outcome(
        db=db,
        event_type=FraudEventType.CLEAN_ORDER,
        reason=f"Order {order.order_number} delivered with no complaint raised.",
        customer_id=order.customer_id,
        delivery_partner_id=order.delivery_partner_id,
        restaurant_id=order.restaurant_id,
        order_id=order.id,
        commit=commit,
    )


def adjust_manually(
    db: Session,
    subject_type: str,
    subject_id: str,
    new_score: Decimal,
    reason: str,
    admin_user_id: str,
    commit: bool = False,
) -> Optional[FraudEvent]:
    """Set a score by hand. Admin only, and always recorded as an event.

    An edited score is never silently different from the history behind it.
    """
    subject = _subject(db, subject_type, subject_id)
    if subject is None:
        return None

    before = Decimal(subject.fraud_score)
    target = _clamp(Decimal(new_score))

    return record_event(
        db=db,
        subject_type=subject_type,
        subject_id=subject_id,
        event_type=FraudEventType.MANUAL_ADJUSTMENT,
        reason=f"Admin adjustment: {reason}",
        delta_override=target - before,
        actor_user_id=admin_user_id,
        commit=commit,
    )


def recompute_from_ledger(db: Session, subject_type: str, subject_id: str) -> Decimal:
    """Rebuild a cached score from its events, clamping at each step.

    Order matters: clamping only at the end would let a score that bottomed out
    at zero silently carry negative history.
    """
    subject = _subject(db, subject_type, subject_id)
    if subject is None:
        return MAX_SCORE

    events = (
        db.query(FraudEvent)
        .filter(
            FraudEvent.subject_type == subject_type,
            FraudEvent.subject_id == subject_id,
        )
        .order_by(FraudEvent.created_at.asc())
        .all()
    )

    score = MAX_SCORE
    for event in events:
        score = _clamp(score + Decimal(event.delta))

    subject.fraud_score = score
    return score


def get_band(db: Session, score: Decimal) -> TrustBand:
    return settings_service.get_trust_band(db, Decimal(score))


_FAULT_EVENTS = {
    FraudSubjectType.RESTAURANT.value: {
        FraudEventType.RESTAURANT_FAULT_FOREIGN_OBJECT.value,
        FraudEventType.RESTAURANT_FAULT_MISSING_ITEM.value,
        FraudEventType.RESTAURANT_FAULT_SPILLAGE.value,
    },
    FraudSubjectType.DELIVERY_PARTNER.value: {
        FraudEventType.TAMPER_IN_TRANSIT.value,
    },
    FraudSubjectType.CUSTOMER.value: {
        FraudEventType.CLAIM_PROVEN_FALSE.value,
        FraudEventType.CHANGED_AFTER_HANDOVER.value,
        FraudEventType.DUPLICATE_EVIDENCE_CLOSED.value,
    },
}


def summarise(
    db: Session, subject_type: str, subject_id: str, recent: int = 10
) -> Optional[TrustSummary]:
    """Score, band, fault rate and recent history, for the admin console."""
    subject = _subject(db, subject_type, subject_id)
    if subject is None:
        return None

    events = (
        db.query(FraudEvent)
        .filter(
            FraudEvent.subject_type == subject_type,
            FraudEvent.subject_id == subject_id,
        )
        .order_by(FraudEvent.created_at.desc())
        .all()
    )

    if subject_type == FraudSubjectType.CUSTOMER.value:
        name = subject.user.full_name if subject.user else "Customer"
        orders = db.query(Order).filter(Order.customer_id == subject_id).count()
    elif subject_type == FraudSubjectType.DELIVERY_PARTNER.value:
        name = subject.user.full_name if subject.user else "Delivery Partner"
        orders = db.query(Order).filter(Order.delivery_partner_id == subject_id).count()
    else:
        name = subject.name
        orders = db.query(Order).filter(Order.restaurant_id == subject_id).count()

    fault_types = _FAULT_EVENTS.get(subject_type, set())
    score = Decimal(subject.fraud_score)

    return TrustSummary(
        subject_type=subject_type,
        subject_id=subject_id,
        name=name,
        score=score,
        band=get_band(db, score),
        event_count=len(events),
        orders=orders,
        confirmed_faults=sum(1 for e in events if e.event_type in fault_types),
        recent_events=[
            {
                "id": e.id,
                "event_type": e.event_type,
                "delta": float(e.delta),
                "score_before": float(e.score_before),
                "score_after": float(e.score_after),
                "reason": e.reason,
                "complaint_id": e.complaint_id,
                "order_id": e.order_id,
                "created_at": e.created_at,
            }
            for e in events[:recent]
        ],
    )


def window_start(db: Session) -> datetime:
    """Start of the rolling goodwill window."""
    days = settings_service.get_int(db, settings_service.GOODWILL_WINDOW_DAYS, 30)
    return datetime.utcnow() - timedelta(days=days)


# ---------------------------------------------------------------------------
# Mapping a decision onto a ledger event
# ---------------------------------------------------------------------------

def event_type_for_decision(decision, category: str, goodwill_used: int = 0) -> FraudEventType:
    """Which ledger event one complaint decision produces.

    The important case is the dull-looking one: an **unverifiable** outcome maps
    to INCONCLUSIVE and costs nobody anything. A claim the system simply could
    not check is not evidence of bad faith, and treating it as such would
    penalise honest customers for the limits of a sealed-package photograph.
    """
    from backend.models.enums import ComplaintCategory, DecisionStatus

    status = decision.status

    if status == DecisionStatus.APPROVED:
        if decision.unverifiable:
            return FraudEventType.UNVERIFIABLE_MAJOR_PAID
        if decision.fault == "DELIVERY_PARTNER":
            return FraudEventType.TAMPER_IN_TRANSIT
        if decision.fault == "RESTAURANT":
            if category == ComplaintCategory.FOREIGN_OBJECT.value:
                return FraudEventType.RESTAURANT_FAULT_FOREIGN_OBJECT
            if category == ComplaintCategory.FOOD_SPILLAGE.value:
                return FraudEventType.RESTAURANT_FAULT_SPILLAGE
            return FraudEventType.RESTAURANT_FAULT_MISSING_ITEM
        return FraudEventType.INCONCLUSIVE

    if status == DecisionStatus.GOODWILL:
        return (
            FraudEventType.GOODWILL_REPEAT if goodwill_used >= 1
            else FraudEventType.GOODWILL_FIRST
        )

    if status == DecisionStatus.REJECTED:
        # Rejected because nothing could be confirmed is not the same as
        # rejected because the opposite was proven.
        if decision.unverifiable:
            return FraudEventType.INCONCLUSIVE
        if decision.details.get("attribution") == "AFTER_HANDOVER":
            return FraudEventType.CHANGED_AFTER_HANDOVER
        if decision.fault == "CUSTOMER":
            return FraudEventType.CLAIM_PROVEN_FALSE
        return FraudEventType.INCONCLUSIVE

    if status == DecisionStatus.ESCALATED:
        # Nobody moves until a person decides.
        return FraudEventType.PENDING_REVIEW

    return FraudEventType.INCONCLUSIVE


def event_type_for_closure(reason, repeat: bool) -> FraudEventType:
    """Which ledger event a terminal closure produces."""
    from backend.models.enums import ClosureReason

    if reason == ClosureReason.DUPLICATE_EVIDENCE:
        return (
            FraudEventType.DUPLICATE_EVIDENCE_CLOSED if repeat
            else FraudEventType.DUPLICATE_EVIDENCE_WARNING
        )
    if reason == ClosureReason.SCENE_MISMATCH:
        return (
            FraudEventType.SCENE_MISMATCH_CLOSED if repeat
            else FraudEventType.SCENE_MISMATCH_WARNING
        )
    if reason == ClosureReason.TIMER_EXPIRED:
        return FraudEventType.COMPLAINT_ABANDONED
    # A photo too poor to read is a camera problem, not misconduct.
    return FraudEventType.INCONCLUSIVE
