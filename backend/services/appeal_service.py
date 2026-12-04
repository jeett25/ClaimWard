"""Appeals against a decision or a penalty — for all three parties.

**An appeal targets an event, never "my score."** Design doc §8 rule 5 makes
trust scores admin-visible only, because a visible score is a gameable one: a
courier who knows they sit at 52 against a floor of 50 knows exactly how much
room they have. An appeal against a number the appellant is not allowed to see
would contradict that outright.

So a customer appeals *"complaint CMP-1042 was wrongly rejected"*, a restaurant
*"this confirmed fault was not ours"*, a courier *"this tamper flag was wrong"*.
The admin sees the score and adjusts it; the appellant never learns it. Rule 5
stays intact, §8 needs no amendment, and all three parties get a real route —
which also closes the old gap where restaurants could contest nothing.

A restaurant may additionally be shown its **confirmed-fault count**: factual,
already computed by `fraud_score_service.summarise`, and the thing it would
actually dispute. The score stays hidden.

**Rate-limited, for §7's reason.** If appealing is free it becomes the default
path, exactly as a human-review button on first contact would. One open appeal
per subject, plus a cooldown after a decided one.

**The admin decision writes no new score path.** It reuses
`fraud_score_service.adjust_manually`, so the only things that ever move a score
remain the rules engine and an admin adjustment — §8 rule 4.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import List, Optional, Tuple

from sqlalchemy.orm import Session

from backend.models.entities import (
    Complaint, CustomerProfile, DeliveryPartnerProfile, FraudEvent, Restaurant,
    RestaurantStaff, ScoreAppeal, User,
)
from backend.models.enums import AppealStatus, FraudSubjectType, UserRole
from backend.services import fraud_score_service, settings_service

logger = logging.getLogger(__name__)


class AppealError(Exception):
    """A refusal carrying text fit to show the appellant."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def subject_for_user(db: Session, user: User) -> Tuple[Optional[str], Optional[str]]:
    """Which trust subject this user is, as `(subject_type, subject_id)`.

    An admin is not a trust subject and gets `(None, None)` -- admins are not
    scored, so there is nothing for them to appeal.
    """
    if user.role == UserRole.CUSTOMER.value:
        row = db.query(CustomerProfile).filter(CustomerProfile.user_id == user.id).first()
        return (FraudSubjectType.CUSTOMER.value, row.id) if row else (None, None)

    if user.role == UserRole.DELIVERY_PARTNER.value:
        row = db.query(DeliveryPartnerProfile).filter(
            DeliveryPartnerProfile.user_id == user.id
        ).first()
        return (FraudSubjectType.DELIVERY_PARTNER.value, row.id) if row else (None, None)

    if user.role == UserRole.RESTAURANT.value:
        # A restaurant has several staff; the subject is the restaurant.
        staff = db.query(RestaurantStaff).filter(RestaurantStaff.user_id == user.id).first()
        return (FraudSubjectType.RESTAURANT.value, staff.restaurant_id) if staff else (None, None)

    return (None, None)


def has_open_appeal(db: Session, subject_type: str, subject_id: str) -> bool:
    """Used by the refresh job as well as by the submission check."""
    return (
        db.query(ScoreAppeal.id)
        .filter(
            ScoreAppeal.subject_type == subject_type,
            ScoreAppeal.subject_id == subject_id,
            ScoreAppeal.status == AppealStatus.OPEN.value,
        )
        .first()
        is not None
    )


def _cooldown_block(db: Session, subject_type: str, subject_id: str) -> Optional[str]:
    """Whether a decided appeal is still inside its cooldown."""
    days = settings_service.get_int(db, settings_service.APPEAL_COOLDOWN_DAYS, 30)
    if days <= 0:
        return None

    last = (
        db.query(ScoreAppeal)
        .filter(
            ScoreAppeal.subject_type == subject_type,
            ScoreAppeal.subject_id == subject_id,
            ScoreAppeal.status != AppealStatus.OPEN.value,
            ScoreAppeal.decided_at.isnot(None),
        )
        .order_by(ScoreAppeal.decided_at.desc())
        .first()
    )
    if last is None:
        return None

    ready_at = last.decided_at + timedelta(days=days)
    if datetime.utcnow() >= ready_at:
        return None

    remaining = max(1, (ready_at - datetime.utcnow()).days + 1)
    return (
        f"Your last appeal was decided recently. You can raise another in "
        f"{remaining} day{'s' if remaining != 1 else ''}."
    )


def submit_appeal(
    db: Session,
    user: User,
    reason: str,
    fraud_event_id: Optional[str] = None,
    complaint_id: Optional[str] = None,
) -> ScoreAppeal:
    """Raise an appeal against a specific event or complaint."""
    subject_type, subject_id = subject_for_user(db, user)
    if not subject_type:
        raise AppealError("Your account has no trust record to appeal against.")

    if not (reason or "").strip():
        raise AppealError("Please say why you believe the decision was wrong.")

    # An appeal against nothing in particular is an appeal against the score,
    # which is what rule 5 forbids. Requiring a target is the mechanism that
    # keeps the rule intact rather than a convention someone can forget.
    if not fraud_event_id and not complaint_id:
        raise AppealError(
            "An appeal must name the decision or the penalty you are "
            "contesting."
        )

    if fraud_event_id:
        event = db.query(FraudEvent).filter(FraudEvent.id == fraud_event_id).first()
        if event is None:
            raise AppealError("That record could not be found.")
        # Not merely "not yours" -- confirming someone else's event exists
        # would leak that it does. Same message either way.
        if event.subject_type != subject_type or event.subject_id != subject_id:
            raise AppealError("That record could not be found.")

    if complaint_id:
        complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
        if complaint is None:
            raise AppealError("That complaint could not be found.")
        if not _complaint_concerns(db, complaint, subject_type, subject_id):
            raise AppealError("That complaint could not be found.")

    if has_open_appeal(db, subject_type, subject_id):
        raise AppealError(
            "You already have an appeal open. Our team will reply on that one "
            "rather than on a second."
        )

    blocked = _cooldown_block(db, subject_type, subject_id)
    if blocked:
        raise AppealError(blocked)

    appeal = ScoreAppeal(
        subject_type=subject_type,
        subject_id=subject_id,
        raised_by_user_id=user.id,
        fraud_event_id=fraud_event_id,
        complaint_id=complaint_id,
        reason=reason.strip(),
        status=AppealStatus.OPEN.value,
    )
    db.add(appeal)
    db.commit()
    db.refresh(appeal)
    logger.info("Appeal %s raised by %s %s", appeal.id, subject_type, subject_id)
    return appeal


def _complaint_concerns(
    db: Session, complaint: Complaint, subject_type: str, subject_id: str
) -> bool:
    """Whether this party is implicated in this complaint.

    A complaint names a customer directly but implicates the restaurant and the
    courier only through the order it was filed against.
    """
    if subject_type == FraudSubjectType.CUSTOMER.value:
        return complaint.customer_id == subject_id

    order = complaint.order
    if order is None:
        return False
    if subject_type == FraudSubjectType.RESTAURANT.value:
        return order.restaurant_id == subject_id
    return order.delivery_partner_id == subject_id


def decide_appeal(
    db: Session,
    appeal: ScoreAppeal,
    uphold: bool,
    note: str,
    admin_user_id: str,
    new_score: Optional[float] = None,
) -> ScoreAppeal:
    """Admin decision. Upholding may adjust the score; rejecting never does.

    An upheld appeal with no `new_score` is legitimate: the admin may agree the
    complaint was mishandled without concluding the score is wrong.
    """
    if appeal.status != AppealStatus.OPEN.value:
        raise AppealError("This appeal has already been decided.")
    if not (note or "").strip():
        raise AppealError("A decision note is required.")

    appeal.status = (
        AppealStatus.UPHELD.value if uphold else AppealStatus.REJECTED.value
    )
    appeal.decision_note = note.strip()
    appeal.decided_by_user_id = admin_user_id
    appeal.decided_at = datetime.utcnow()

    if uphold and new_score is not None:
        # No new score-mutation path: this is the existing admin adjustment,
        # which writes a MANUAL_ADJUSTMENT row with its mandatory reason, so
        # section 8 rule 4 still holds -- only the rules engine and an admin
        # adjustment ever move a score.
        fraud_score_service.adjust_manually(
            db=db,
            subject_type=appeal.subject_type,
            subject_id=appeal.subject_id,
            new_score=new_score,
            reason=f"Appeal {appeal.id} upheld: {note.strip()[:300]}",
            admin_user_id=admin_user_id,
        )

    db.commit()
    db.refresh(appeal)
    return appeal


def list_open(db: Session) -> List[ScoreAppeal]:
    """Oldest first: a queue sorted newest-first starves its oldest items."""
    return (
        db.query(ScoreAppeal)
        .filter(ScoreAppeal.status == AppealStatus.OPEN.value)
        .order_by(ScoreAppeal.created_at.asc())
        .all()
    )
