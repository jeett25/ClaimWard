"""Appeal endpoints, shared by all three parties.

One router rather than three, because the rule is identical whoever is
appealing and duplicating it per role is how three copies drift apart.
`appeal_service.subject_for_user` resolves the caller to their trust subject.

**No response here ever contains a score.** That is §8 rule 5, and it is the
reason this router returns what a party is *entitled* to see — their own
appeals, and for a restaurant its confirmed-fault count — rather than reusing
the admin trust serialisation. A test asserts it against every endpoint below.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.api.deps import get_current_user, require_roles
from backend.database.session import get_db
from backend.models.entities import ScoreAppeal, User
from backend.models.enums import FraudSubjectType, UserRole
from backend.services import appeal_service, fraud_score_service

router = APIRouter(prefix="/appeals", tags=["Score Appeals"])

APPEALABLE_ROLES = [
    UserRole.CUSTOMER.value,
    UserRole.RESTAURANT.value,
    UserRole.DELIVERY_PARTNER.value,
]


class AppealCreate(BaseModel):
    reason: str = Field(min_length=10, max_length=2000)
    # One of these must be set. Enforced in the service, because an appeal
    # against nothing in particular is an appeal against the score.
    fraud_event_id: Optional[str] = None
    complaint_id: Optional[str] = None


def _out(appeal: ScoreAppeal) -> Dict[str, Any]:
    """An appeal as its own author may see it. No score, by construction."""
    return {
        "id": appeal.id,
        "status": appeal.status,
        "reason": appeal.reason,
        "fraud_event_id": appeal.fraud_event_id,
        "complaint_id": appeal.complaint_id,
        "complaint_number": (
            appeal.complaint.complaint_number if appeal.complaint else None
        ),
        "decision_note": appeal.decision_note,
        "decided_at": appeal.decided_at,
        "created_at": appeal.created_at,
    }


@router.get("/eligible")
def appealable_records(
    current_user: User = Depends(require_roles(APPEALABLE_ROLES)),
    db: Session = Depends(get_db),
):
    """What this party may appeal, and what they are allowed to know about it.

    Deliberately **not** their score. A restaurant gets its confirmed-fault
    count and its order volume -- factual, already computed, and the thing it
    would actually dispute -- while the score behind them stays hidden. §8
    rule 5 holds: a visible score is a gameable one.
    """
    subject_type, subject_id = appeal_service.subject_for_user(db, current_user)
    if not subject_type:
        raise HTTPException(status_code=404, detail="No trust record for this account.")

    summary = fraud_score_service.summarise(db, subject_type, subject_id, recent=25)
    if summary is None:
        return {"subject_type": subject_type, "events": [], "confirmed_faults": 0}

    # Only events that actually moved the score are worth contesting; a
    # zero-delta row (RETRY_OFFERED, PENDING_REVIEW) penalised nobody.
    events = [
        {
            "fraud_event_id": e["id"],
            "event_type": e["event_type"],
            "reason": e["reason"],
            "complaint_id": e["complaint_id"],
            "created_at": e["created_at"],
        }
        for e in summary.recent_events
        if float(e["delta"]) < 0
    ]

    return {
        "subject_type": subject_type,
        "confirmed_faults": summary.confirmed_faults,
        "orders": summary.orders,
        "fault_rate_per_100": summary.fault_rate_per_100,
        "events": events,
        "has_open_appeal": appeal_service.has_open_appeal(db, subject_type, subject_id),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def raise_appeal(
    body: AppealCreate,
    current_user: User = Depends(require_roles(APPEALABLE_ROLES)),
    db: Session = Depends(get_db),
):
    try:
        appeal = appeal_service.submit_appeal(
            db=db,
            user=current_user,
            reason=body.reason,
            fraud_event_id=body.fraud_event_id,
            complaint_id=body.complaint_id,
        )
    except appeal_service.AppealError as refused:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=refused.message
        )
    return _out(appeal)


@router.get("/mine")
def my_appeals(
    current_user: User = Depends(require_roles(APPEALABLE_ROLES)),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    subject_type, subject_id = appeal_service.subject_for_user(db, current_user)
    if not subject_type:
        return []
    rows = (
        db.query(ScoreAppeal)
        .filter(
            ScoreAppeal.subject_type == subject_type,
            ScoreAppeal.subject_id == subject_id,
        )
        .order_by(ScoreAppeal.created_at.desc())
        .all()
    )
    return [_out(r) for r in rows]
