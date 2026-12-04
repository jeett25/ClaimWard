"""Periodic trust-score recovery.

A trust score that only ever falls is a one-way ratchet: a customer penalised
once for a claim they could not prove carries it forever, and a restaurant that
fixed its kitchen two years ago is still paying for it. So scores recover over
time.

**Decay toward 100, never a reset.** This is the decision the whole module
turns on. Setting everyone back to 100 each interval makes the ledger gameable
-- offend, wait out the interval, repeat indefinitely -- because although
`fraud_events` survives, the *derived score* is what actually gates decisions.
A reset is therefore functionally amnesia. Moving each score a fixed step
toward 100 instead gives genuine rehabilitation (46 -> 61 -> 76 -> 91 -> 100
over four intervals at the default) while a fresh penalty still bites at any
point along the way.

**Every refresh writes a ledger row.** `fraud_events` is append-only and every
score must stay explainable by the rows behind it; a score that moved with no
row is a score nobody can audit. The rows also serve a second purpose: the
newest `PERIODIC_REFRESH` row per subject is how "when was this last
refreshed?" is answered, so the feature needs no extra column and no extra
migration.

**Recovery must be earned, not merely waited out.** A subject is skipped unless
they have a `CLEAN_ORDER` more recent than their last penalty. Without this the
refresh silently undoes the account-cycling defence: a new account penalised
-35 for its first unprovable claim would be handed +15 ninety days later having
done nothing at all, and could claim again. "The way back is clean orders"
stops being true the moment time alone is enough.

**Subjects with an open case are skipped.** Refreshing someone mid-dispute
would move the number a reviewer is currently looking at, and could lift a
subject out of the band that caused the escalation while the escalation is
still open.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.models.entities import (
    Complaint, CustomerProfile, DeliveryPartnerProfile, FraudEvent, Restaurant,
)
from backend.models.enums import ComplaintStatus, FraudEventType, FraudSubjectType
from backend.services import fraud_score_service, settings_service

logger = logging.getLogger(__name__)

_SUBJECT_MODELS = {
    FraudSubjectType.CUSTOMER.value: CustomerProfile,
    FraudSubjectType.DELIVERY_PARTNER.value: DeliveryPartnerProfile,
    FraudSubjectType.RESTAURANT.value: Restaurant,
}

# Complaints that mean a subject is mid-dispute.
_OPEN_FOR_REVIEW = (
    ComplaintStatus.ESCALATED.value,
    ComplaintStatus.MANUAL_REVIEW.value,
)


@dataclass
class RefreshOutcome:
    """What one run did, or would have done under --dry-run."""
    refreshed: int = 0
    skipped_at_max: int = 0
    skipped_too_soon: int = 0
    skipped_open_case: int = 0
    skipped_unearned: int = 0
    details: List[Dict[str, object]] = field(default_factory=list)

    @property
    def considered(self) -> int:
        return (
            self.refreshed + self.skipped_at_max + self.skipped_too_soon
            + self.skipped_open_case + self.skipped_unearned
        )


def last_refreshed_at(db: Session, subject_type: str, subject_id: str) -> Optional[datetime]:
    """When this subject was last refreshed, from the ledger itself.

    Deliberately derived rather than stored. `fraud_events` is append-only and
    already indexed on (subject_type, subject_id, created_at), so the newest
    PERIODIC_REFRESH row is the authoritative answer -- and a cached column
    could disagree with the history it is meant to summarise.
    """
    return (
        db.query(func.max(FraudEvent.created_at))
        .filter(
            FraudEvent.subject_type == subject_type,
            FraudEvent.subject_id == subject_id,
            FraudEvent.event_type == FraudEventType.PERIODIC_REFRESH.value,
        )
        .scalar()
    )


def _has_earned_recovery(db: Session, subject_type: str, subject_id: str) -> bool:
    """Whether this subject has behaved well since their last penalty.

    Recovery is meant to reward good behaviour over time, not the passage of
    time on its own. A subject whose most recent negative event is newer than
    their most recent `CLEAN_ORDER` has done nothing since being penalised, and
    handing them points back would make the penalty expire rather than be
    worked off.

    This matters most for the account-cycling defence: a new account docked
    heavily for its first unprovable claim must earn the capability back with
    real orders, and a timer that restores it regardless would make that
    defence decorative.

    A subject with no penalties at all has nothing to earn back and passes.
    """
    last_penalty = (
        db.query(func.max(FraudEvent.created_at))
        .filter(
            FraudEvent.subject_type == subject_type,
            FraudEvent.subject_id == subject_id,
            FraudEvent.delta < 0,
        )
        .scalar()
    )
    if last_penalty is None:
        return True

    last_clean = (
        db.query(func.max(FraudEvent.created_at))
        .filter(
            FraudEvent.subject_type == subject_type,
            FraudEvent.subject_id == subject_id,
            FraudEvent.event_type == FraudEventType.CLEAN_ORDER.value,
        )
        .scalar()
    )
    return last_clean is not None and last_clean > last_penalty


def _has_open_case(db: Session, subject_type: str, subject_id: str) -> bool:
    """Whether this subject is mid-dispute and must not be touched.

    Customers are matched directly. A restaurant or courier is matched through
    the order, since a complaint names a customer but only implicates the other
    two parties via the order it was filed against.

    An open score **appeal** counts too, added in Phase 2c alongside the
    `score_appeals` table: refreshing a subject whose appeal is being read
    would move the very number the reviewer is weighing.
    """
    # Imported here rather than at module scope: appeal_service imports
    # fraud_score_service, and a top-level import would close the cycle.
    from backend.services import appeal_service

    if appeal_service.has_open_appeal(db, subject_type, subject_id):
        return True

    query = db.query(Complaint.id).filter(Complaint.status.in_(_OPEN_FOR_REVIEW))

    if subject_type == FraudSubjectType.CUSTOMER.value:
        return query.filter(Complaint.customer_id == subject_id).first() is not None

    from backend.models.entities import Order

    query = query.join(Order, Complaint.order_id == Order.id)
    if subject_type == FraudSubjectType.RESTAURANT.value:
        query = query.filter(Order.restaurant_id == subject_id)
    else:
        query = query.filter(Order.delivery_partner_id == subject_id)
    return query.first() is not None


def apply_refresh(db: Session, dry_run: bool = False, now: Optional[datetime] = None) -> RefreshOutcome:
    """Move every eligible subject one step toward 100.

    Idempotent within an interval: a subject refreshed less than
    `score_refresh_interval_days` ago is skipped, so running this twice in one
    day does nothing the second time. That is what makes it safe to wire to a
    platform scheduler whose delivery guarantees are at-least-once.
    """
    moment = now or datetime.utcnow()
    interval = timedelta(days=settings_service.get_int(
        db, settings_service.SCORE_REFRESH_INTERVAL_DAYS, 90
    ))
    step = Decimal(str(settings_service.get_float(
        db, settings_service.SCORE_REFRESH_RECOVERY_POINTS, 15.0
    )))
    outcome = RefreshOutcome()

    for subject_type, model in _SUBJECT_MODELS.items():
        for subject in db.query(model).all():
            score = Decimal(subject.fraud_score)

            # Nothing to recover, so no row: a ledger full of zero-delta
            # refreshes for healthy subjects buries the rows that matter.
            if score >= fraud_score_service.MAX_SCORE:
                outcome.skipped_at_max += 1
                continue

            previous = last_refreshed_at(db, subject_type, subject.id)
            if previous is not None and (moment - previous) < interval:
                outcome.skipped_too_soon += 1
                continue

            if _has_open_case(db, subject_type, subject.id):
                logger.info(
                    "Skipping refresh for %s %s: open case.", subject_type, subject.id
                )
                outcome.skipped_open_case += 1
                continue

            if not _has_earned_recovery(db, subject_type, subject.id):
                logger.info(
                    "Skipping refresh for %s %s: no clean order since the last "
                    "penalty.", subject_type, subject.id,
                )
                outcome.skipped_unearned += 1
                continue

            # Clamped, so the last step lands exactly on 100 rather than over.
            target = min(fraud_score_service.MAX_SCORE, score + step)
            delta = target - score

            outcome.refreshed += 1
            outcome.details.append({
                "subject_type": subject_type,
                "subject_id": subject.id,
                "score_before": float(score),
                "score_after": float(target),
                "delta": float(delta),
            })

            if dry_run:
                continue

            fraud_score_service.record_event(
                db=db,
                subject_type=subject_type,
                subject_id=subject.id,
                event_type=FraudEventType.PERIODIC_REFRESH,
                reason=(
                    f"Periodic recovery: +{delta} toward 100 after "
                    f"{interval.days} days."
                ),
                # Computed per subject because of the clamp, so it cannot come
                # from the fixed weights table.
                delta_override=delta,
            )

    if dry_run:
        db.rollback()
    else:
        db.commit()

    logger.info(
        "Score refresh %s: %d refreshed, %d at max, %d too soon, %d open case, "
        "%d unearned.",
        "simulated" if dry_run else "applied",
        outcome.refreshed, outcome.skipped_at_max, outcome.skipped_too_soon,
        outcome.skipped_open_case, outcome.skipped_unearned,
    )
    return outcome
