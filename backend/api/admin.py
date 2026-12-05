import uuid
from decimal import Decimal
from typing import List, Optional
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import func

from backend.database.session import get_db
from backend.models.entities import (
    Order, Complaint, ComplaintDecision, ModelInferenceResult,
    RefundTransaction, AdminAuditLog, User, OrderEvidence, ComplaintEvidence,
    CustomerProfile, DeliveryPartnerProfile, Restaurant, ComplaintConversation,
    ScoreAppeal
)
from backend.models.enums import (
    UserRole, ComplaintStatus, DecisionStatus, RefundStatus, FraudSubjectType,
    FraudEventType, EvidenceType
)
from backend.schemas.admin import (
    AdminMetricsOut, ComplaintOverrideRequest, RefundTransactionOut, AdminAuditLogOut,
    TrustSummaryOut, TrustAdjustRequest, SettingUpdateRequest
)
from backend.schemas.complaint import ComplaintOut
from backend.schemas.customer import OrderOut
from backend.api.deps import require_roles
from backend.api.customer import format_complaint_out, format_order_out
from backend.services.refund_service import execute_refund_transaction, RefundPolicyViolation
from backend.services import telemetry_service
from backend.services.telemetry_service import DEFAULT_WINDOW
from backend.services import (
    appeal_service, evidence_report, fraud_score_service, settings_service
)
from pydantic import BaseModel, Field

router = APIRouter(prefix="/admin", tags=["Admin Portal"])

@router.get("/metrics", response_model=AdminMetricsOut)
def get_admin_metrics(
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    total_orders = db.query(Order).count()
    active_orders = db.query(Order).filter(Order.status.notin_(["DELIVERED", "CANCELLED"])).count()
    delivered_orders = db.query(Order).filter(Order.status == "DELIVERED").count()

    total_complaints = db.query(Complaint).count()
    pending_ai_review = db.query(Complaint).filter(Complaint.status.in_(["PENDING", "PROCESSING", "MANUAL_REVIEW"])).count()
    approved_complaints = db.query(Complaint).filter(Complaint.status.in_(["APPROVED", "RESOLVED"])).count()
    rejected_complaints = db.query(Complaint).filter(Complaint.status == "REJECTED").count()
    escalated_complaints = db.query(Complaint).filter(Complaint.status == "ESCALATED").count()

    total_refund_amount = db.query(func.coalesce(func.sum(RefundTransaction.amount), Decimal("0.00"))).scalar()

    return {
        "total_orders": total_orders,
        "active_orders": active_orders,
        "delivered_orders": delivered_orders,
        "total_complaints": total_complaints,
        "pending_ai_review": pending_ai_review,
        "approved_complaints": approved_complaints,
        "rejected_complaints": rejected_complaints,
        "escalated_complaints": escalated_complaints,
        "total_refund_amount": Decimal(str(total_refund_amount))
    }

@router.get("/telemetry")
def get_admin_telemetry(
    window: str = DEFAULT_WINDOW,
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    """Aggregates over telemetry the system has always recorded but never read.

    Separate from `/metrics` on purpose. That endpoint answers "how big is
    this deployment" with lifetime counts and is cheap; this one answers "how
    is it behaving lately" and scans a window of inference rows. Merging them
    would make every dashboard poll pay for both.

    `window` is one of 24h, 7d, 30d, all. An unknown value falls back to the
    default rather than erroring -- the response says which window it used, so
    a stale bookmark shows data instead of a 422.
    """
    return telemetry_service.build(db, window)


@router.get("/orders", response_model=List[OrderOut])
def list_all_orders(
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    orders = db.query(Order).order_by(Order.created_at.desc()).all()
    return [format_order_out(o, db) for o in orders]

@router.get("/complaints", response_model=List[ComplaintOut])
def list_all_complaints(
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    complaints = db.query(Complaint).order_by(Complaint.created_at.desc()).all()
    return [format_complaint_out(c, db) for c in complaints]

@router.get("/complaints/{complaint_id}", response_model=ComplaintOut)
def get_complaint_detail(
    complaint_id: str,
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    return format_complaint_out(complaint, db)

@router.post("/complaints/{complaint_id}/override", response_model=ComplaintOut)
def override_complaint_decision(
    complaint_id: str,
    req: ComplaintOverrideRequest,
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")

    order = complaint.order
    prev_decision_record = complaint.decisions[-1] if complaint.decisions else None
    prev_decision_str = prev_decision_record.decision if prev_decision_record else complaint.status

    # Enforce non-negotiable refund invariants:
    # Rule D: Manual override cannot bypass limits!
    if req.decision == "APPROVED" and req.refund_amount > Decimal("0.00"):
        if order.refunded_amount >= order.refundable_amount:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This order has already been fully refunded. Additional monetary refunds are not permitted."
            )
        remaining = order.refundable_amount - order.refunded_amount
        if req.refund_amount > remaining:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Admin override rejected: Refund of ₹{req.refund_amount:.2f} exceeds remaining refundable balance (₹{remaining:.2f}). Total refunds cannot exceed order value."
            )

    # 1. Create Override Decision Record (preserves original AI result!)
    new_dec = ComplaintDecision(
        complaint_id=complaint.id,
        decision=req.decision,
        recommended_refund_amount=req.refund_amount,
        confidence_score=Decimal("1.0000"),
        explanation=f"Manual Admin Override: {req.override_reason}",
        is_automated=False,
        decided_by_user_id=current_user.id,
        previous_decision=prev_decision_str,
        override_reason=req.override_reason,
        decided_at=datetime.utcnow()
    )
    db.add(new_dec)

    # 2. Update complaint status
    complaint.status = req.decision

    # 3. Process refund ledger if applicable
    if req.decision == "APPROVED" and req.refund_amount > Decimal("0.00"):
        idempotency_key = f"admin-override-{complaint.id}-{uuid.uuid4().hex[:6]}"
        try:
            execute_refund_transaction(
                db=db,
                order_id=order.id,
                complaint_id=complaint.id,
                requested_amount=req.refund_amount,
                reason=f"Admin Override: {req.override_reason}",
                actor=current_user,
                idempotency_key=idempotency_key,
                # Whatever the admin stated, or NULL. Deliberately not
                # defaulted to RESTAURANT: the trust-event branch below does
                # assume restaurant fault for an approval, but that assumption
                # does not belong in a financial ledger where a null is honest
                # and a wrong party is a mis-charge.
                fault_party=req.fault_party,
            )
            complaint.status = ComplaintStatus.RESOLVED.value
        except RefundPolicyViolation as rpv:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=rpv.message)

    # 4. Trust ledger. An escalation parked a PENDING_REVIEW row with no
    #    movement, so this is where the real event is written.
    if req.decision == DecisionStatus.APPROVED.value:
        event_type = FraudEventType.RESTAURANT_FAULT_MISSING_ITEM
    elif prev_decision_str == DecisionStatus.APPROVED.value and req.decision == DecisionStatus.REJECTED.value:
        event_type = FraudEventType.ADMIN_OVERTURNED_APPROVAL
    elif req.decision == DecisionStatus.REJECTED.value:
        event_type = FraudEventType.CLAIM_PROVEN_FALSE
    else:
        event_type = FraudEventType.PENDING_REVIEW

    fraud_score_service.record_outcome(
        db=db,
        event_type=event_type,
        reason=f"Admin override on {complaint.complaint_number}: {req.override_reason}"[:500],
        customer_id=complaint.customer_id,
        delivery_partner_id=order.delivery_partner_id,
        restaurant_id=order.restaurant_id,
        complaint_id=complaint.id,
        order_id=order.id,
    )

    # 5. Audit Log
    audit = AdminAuditLog(
        user_id=current_user.id,
        action="OVERRIDE_COMPLAINT",
        target_type="Complaint",
        target_id=complaint.id,
        details={
            "complaint_number": complaint.complaint_number,
            "previous_decision": prev_decision_str,
            "new_decision": req.decision,
            "refund_amount": str(req.refund_amount),
            "reason": req.override_reason
        }
    )
    db.add(audit)
    db.commit()
    db.refresh(complaint)

    return format_complaint_out(complaint, db)

@router.get("/refunds", response_model=List[RefundTransactionOut])
def list_refund_transactions(
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    txs = db.query(RefundTransaction).order_by(RefundTransaction.created_at.desc()).all()
    results = []
    for tx in txs:
        results.append({
            "id": tx.id,
            "order_id": tx.order_id,
            "order_number": tx.order.order_number if tx.order else "N/A",
            "complaint_id": tx.complaint_id,
            "complaint_number": tx.complaint.complaint_number if tx.complaint else "N/A",
            "amount": tx.amount,
            "status": tx.status,
            "reason": tx.reason,
            "fault_party": tx.fault_party,
            "processed_by": tx.processed_by_user.full_name if tx.processed_by_user else "System",
            "created_at": tx.created_at
        })
    return results

@router.get("/audit-logs", response_model=List[AdminAuditLogOut])
def list_audit_logs(
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    logs = db.query(AdminAuditLog).order_by(AdminAuditLog.created_at.desc()).all()
    results = []
    for log in logs:
        results.append({
            "id": log.id,
            "user_id": log.user_id,
            "user_name": log.user.full_name if log.user else "Admin",
            "action": log.action,
            "target_type": log.target_type,
            "target_id": log.target_id,
            "details": log.details,
            "created_at": log.created_at
        })
    return results


# ---------------------------------------------------------------------------
# Trust scores
# ---------------------------------------------------------------------------

@router.get("/trust", response_model=List[TrustSummaryOut])
def list_trust_scores(
    subject_type: Optional[str] = None,
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    """Trust standing for every party, lowest score first.

    Scores are admin-visible only. Customers, restaurants and couriers never
    see their own number, so there is nothing to game.
    """
    wanted = (
        [subject_type] if subject_type
        else [s.value for s in FraudSubjectType]
    )

    summaries = []
    for kind in wanted:
        if kind == FraudSubjectType.CUSTOMER.value:
            ids = [row.id for row in db.query(CustomerProfile).all()]
        elif kind == FraudSubjectType.DELIVERY_PARTNER.value:
            ids = [row.id for row in db.query(DeliveryPartnerProfile).all()]
        else:
            ids = [row.id for row in db.query(Restaurant).all()]

        for subject_id in ids:
            summary = fraud_score_service.summarise(db, kind, subject_id)
            if summary is None:
                continue
            summaries.append({
                "subject_type": summary.subject_type,
                "subject_id": summary.subject_id,
                "name": summary.name,
                "score": float(summary.score),
                "band": summary.band.value,
                "event_count": summary.event_count,
                "orders": summary.orders,
                "confirmed_faults": summary.confirmed_faults,
                "fault_rate_per_100": summary.fault_rate_per_100,
                "recent_events": summary.recent_events,
            })

    return sorted(summaries, key=lambda s: s["score"])


@router.get("/trust/{subject_type}/{subject_id}", response_model=TrustSummaryOut)
def get_trust_detail(
    subject_type: str,
    subject_id: str,
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    summary = fraud_score_service.summarise(db, subject_type, subject_id, recent=50)
    if summary is None:
        raise HTTPException(status_code=404, detail="No trust record for that subject.")
    return {
        "subject_type": summary.subject_type,
        "subject_id": summary.subject_id,
        "name": summary.name,
        "score": float(summary.score),
        "band": summary.band.value,
        "event_count": summary.event_count,
        "orders": summary.orders,
        "confirmed_faults": summary.confirmed_faults,
        "fault_rate_per_100": summary.fault_rate_per_100,
        "recent_events": summary.recent_events,
    }


@router.post("/trust/adjust", response_model=TrustSummaryOut)
def adjust_trust_score(
    req: TrustAdjustRequest,
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    """Set a score by hand.

    The only way a score moves outside the fixed rules, and it is always
    recorded: a MANUAL_ADJUSTMENT ledger row plus an audit entry, so an edited
    score is never silently different from the history behind it.
    """
    event = fraud_score_service.adjust_manually(
        db=db,
        subject_type=req.subject_type,
        subject_id=req.subject_id,
        new_score=req.new_score,
        reason=req.reason,
        admin_user_id=current_user.id,
    )
    if event is None:
        raise HTTPException(status_code=404, detail="No trust record for that subject.")

    db.add(AdminAuditLog(
        user_id=current_user.id,
        action="ADJUST_TRUST_SCORE",
        target_type=req.subject_type,
        target_id=req.subject_id,
        details={
            "score_before": str(event.score_before),
            "score_after": str(event.score_after),
            "delta": str(event.delta),
            "reason": req.reason,
        },
    ))
    db.commit()

    return get_trust_detail(req.subject_type, req.subject_id, current_user, db)


# ---------------------------------------------------------------------------
# Runtime settings
# ---------------------------------------------------------------------------

@router.get("/settings")
def list_settings(
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    """Every tunable value, with its default for comparison."""
    return {
        "settings": settings_service.get_all_settings(db),
        "defaults": settings_service.DEFAULTS,
    }


@router.put("/settings")
def update_setting(
    req: SettingUpdateRequest,
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    if req.key not in settings_service.DEFAULTS:
        raise HTTPException(status_code=400, detail=f"Unknown setting '{req.key}'.")

    previous = settings_service.get_setting(db, req.key)
    settings_service.set_setting(db, req.key, req.value)

    db.add(AdminAuditLog(
        user_id=current_user.id,
        action="UPDATE_SETTING",
        target_type="ApplicationSetting",
        target_id=req.key,
        details={"from": previous, "to": req.value},
    ))
    db.commit()
    settings_service.invalidate_cache()

    return {"key": req.key, "value": settings_service.get_setting(db, req.key)}


# ---------------------------------------------------------------------------
# Evidence review
# ---------------------------------------------------------------------------

@router.get("/complaints/{complaint_id}/evidence")
def get_complaint_evidence(
    complaint_id: str,
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    """Everything behind a verdict, for a reviewer.

    Built by the same function that serves the customer's own explanation, so
    the two can never drift apart. An admin always gets the visual evidence and
    the conversation transcript, whatever the customer-facing setting says:
    that setting controls what a *customer* is shown, not what a reviewer can
    inspect.
    """
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")

    return evidence_report.build(
        db=db, complaint=complaint, include_visual=True, include_transcript=True
    )


def _trust_block(db: Session, subject_type: str, subject_id: Optional[str]) -> Optional[dict]:
    """One party's trust record, flattened for the review screen."""
    if not subject_id:
        return None
    summary = fraud_score_service.summarise(db, subject_type, subject_id, recent=10)
    if summary is None:
        return None
    return {
        "subject_type": summary.subject_type,
        "subject_id": summary.subject_id,
        "name": summary.name,
        "score": float(summary.score),
        "band": summary.band.value,
        "event_count": summary.event_count,
        "orders": summary.orders,
        "confirmed_faults": summary.confirmed_faults,
        # The honest number to read beside the score: a 500-order kitchen and a
        # 50-order kitchen cannot be compared on penalties alone.
        "fault_rate_per_100": summary.fault_rate_per_100,
        "recent_events": summary.recent_events,
    }


@router.get("/escalations")
def list_escalations(
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    """The review queue: complaints the automation did not settle.

    **Oldest first**, not newest. A review queue sorted newest-first quietly
    starves its oldest items, which are precisely the ones someone has been
    waiting on.

    Each row carries its age in hours. There is deliberately no SLA enforced
    anywhere in the code -- nothing could enforce it, and software asserting a
    promise it cannot keep is worse than an honest silence -- so `age_hours` is
    reported and the caller decides what counts as overdue.
    """
    complaints = (
        db.query(Complaint)
        .filter(Complaint.status.in_([
            ComplaintStatus.ESCALATED.value, ComplaintStatus.MANUAL_REVIEW.value,
        ]))
        .order_by(Complaint.created_at.asc())
        .all()
    )

    now = datetime.utcnow()
    rows = []
    for c in complaints:
        latest = c.decisions[-1] if c.decisions else None
        rows.append({
            "id": c.id,
            "complaint_number": c.complaint_number,
            "order_id": c.order_id,
            "order_number": c.order.order_number if c.order else "N/A",
            "customer_name": (
                c.customer.user.full_name
                if c.customer and c.customer.user else "Customer"
            ),
            "category": c.category,
            "claim_magnitude": c.claim_magnitude,
            "status": c.status,
            "attempt_count": c.attempt_count,
            # Distinguishes the two routes into this queue: the customer asked
            # after a confident rejection, or the models could not decide and
            # it arrived on its own.
            "customer_requested": c.human_review_requested_at is not None,
            "requested_at": c.human_review_requested_at,
            "created_at": c.created_at,
            "age_hours": round((now - c.created_at).total_seconds() / 3600.0, 1),
            "order_total": c.order.total_amount if c.order else None,
            "decision": latest.decision if latest else None,
            "explanation": latest.explanation if latest else None,
        })
    return rows


@router.get("/complaints/{complaint_id}/review")
def get_complaint_review(
    complaint_id: str,
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    """Everything a reviewer needs about one complaint, in one read.

    The evidence half is `evidence_report.build` -- the *same* function that
    serves the customer's own explanation -- so what the reviewer sees and what
    the customer was told cannot drift apart.

    The trust half is composed **here, in the admin router**, and deliberately
    not inside `evidence_report`. Section 8 rule 5 makes scores admin-visible
    only, and the surest way to honour that is for the shared builder never to
    know a score exists: there is then no code path, present or future, by
    which the customer endpoint could include one.
    """
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")

    order = complaint.order
    report = evidence_report.build(
        db=db, complaint=complaint, include_visual=True, include_transcript=True
    )

    report["attempts"] = complaint.attempt_count
    report["human_review_eligible"] = bool(complaint.human_review_eligible)
    report["human_review_requested_at"] = complaint.human_review_requested_at
    report["age_hours"] = round(
        (datetime.utcnow() - complaint.created_at).total_seconds() / 3600.0, 1
    )
    # Every photograph, not only the one that produced the verdict: an admin
    # needs to see what the customer tried first as much as what they settled
    # on, and attempt_number is what distinguishes them.
    report["attempt_photos"] = [
        {
            "attempt_number": ev.attempt_number,
            "file_name": ev.file_name,
            "created_at": ev.created_at,
            "capture_source": ev.capture_source,
            "quality_report": ev.quality_report,
            "url": f"/api/storage/{ev.storage_path}",
        }
        for ev in sorted(complaint.evidence_items, key=lambda e: e.attempt_number)
    ]
    report["parties"] = {
        "customer": _trust_block(db, FraudSubjectType.CUSTOMER.value, complaint.customer_id),
        "restaurant": _trust_block(
            db, FraudSubjectType.RESTAURANT.value, order.restaurant_id if order else None
        ),
        "delivery_partner": _trust_block(
            db, FraudSubjectType.DELIVERY_PARTNER.value,
            order.delivery_partner_id if order else None,
        ),
    }
    return report


class AppealDecisionRequest(BaseModel):
    uphold: bool
    note: str = Field(min_length=5)
    # Optional on purpose: an admin may agree a complaint was mishandled
    # without concluding the score itself is wrong.
    new_score: Optional[float] = Field(default=None, ge=0, le=100)


@router.get("/appeals")
def list_appeals(
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    """Open appeals, each beside that subject's ledger history and fault rate.

    The score *is* shown here -- this is the admin console, which is the one
    place section 8 rule 5 permits it. The appellant's own view
    (`/api/appeals/eligible`) deliberately omits it.
    """
    rows = []
    for appeal in appeal_service.list_open(db):
        summary = fraud_score_service.summarise(
            db, appeal.subject_type, appeal.subject_id, recent=15
        )
        rows.append({
            "id": appeal.id,
            "subject_type": appeal.subject_type,
            "subject_id": appeal.subject_id,
            "subject_name": summary.name if summary else "Unknown",
            "reason": appeal.reason,
            "fraud_event_id": appeal.fraud_event_id,
            "complaint_id": appeal.complaint_id,
            "complaint_number": (
                appeal.complaint.complaint_number if appeal.complaint else None
            ),
            "raised_by": (
                appeal.raised_by_user.full_name if appeal.raised_by_user else "Unknown"
            ),
            "created_at": appeal.created_at,
            "age_hours": round(
                (datetime.utcnow() - appeal.created_at).total_seconds() / 3600.0, 1
            ),
            # The reviewer needs the history behind the number, not only the
            # number: an appeal is a claim about the history.
            "score": float(summary.score) if summary else None,
            "band": summary.band.value if summary else None,
            "confirmed_faults": summary.confirmed_faults if summary else 0,
            "orders": summary.orders if summary else 0,
            "fault_rate_per_100": summary.fault_rate_per_100 if summary else 0.0,
            "recent_events": summary.recent_events if summary else [],
        })
    return rows


@router.post("/appeals/{appeal_id}/decide")
def decide_appeal(
    appeal_id: str,
    req: AppealDecisionRequest,
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    """Uphold or reject an appeal, always with a reason and an audit entry."""
    appeal = db.query(ScoreAppeal).filter(ScoreAppeal.id == appeal_id).first()
    if not appeal:
        raise HTTPException(status_code=404, detail="Appeal not found.")

    try:
        appeal = appeal_service.decide_appeal(
            db=db, appeal=appeal, uphold=req.uphold, note=req.note,
            admin_user_id=current_user.id, new_score=req.new_score,
        )
    except appeal_service.AppealError as refused:
        raise HTTPException(status_code=400, detail=refused.message)

    db.add(AdminAuditLog(
        user_id=current_user.id,
        action="DECIDE_APPEAL",
        target_type="ScoreAppeal",
        target_id=appeal.id,
        details={
            "subject_type": appeal.subject_type,
            "subject_id": appeal.subject_id,
            "status": appeal.status,
            "note": appeal.decision_note,
            "new_score": req.new_score,
        },
    ))
    db.commit()

    return {
        "id": appeal.id,
        "status": appeal.status,
        "decision_note": appeal.decision_note,
        "decided_at": appeal.decided_at,
    }


@router.get("/conversations")
def list_conversations(
    current_user = Depends(require_roles([UserRole.ADMIN.value])),
    db: Session = Depends(get_db)
):
    """Every complaint conversation, including the ones that never finished.

    Abandoned conversations matter: a customer who repeatedly opens the
    assistant and lets the capture window lapse is a pattern worth seeing.
    """
    rows = (
        db.query(ComplaintConversation)
        .order_by(ComplaintConversation.created_at.desc())
        .limit(200)
        .all()
    )
    return [
        {
            "id": c.id,
            "order_id": c.order_id,
            "order_number": c.order.order_number if c.order else None,
            "customer_name": (
                c.customer.user.full_name if c.customer and c.customer.user else "Customer"
            ),
            "status": c.status,
            "step": c.step,
            "selected_category": c.selected_category,
            "closure_reason": c.closure_reason,
            "llm_model": c.llm_model,
            "llm_routing": c.llm_routing,
            "message_count": len(c.messages),
            "complaint_id": c.complaints[0].id if c.complaints else None,
            "created_at": c.created_at,
        }
        for c in rows
    ]
