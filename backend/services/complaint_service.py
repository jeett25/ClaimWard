"""Complaint intake and processing.

Order of operations matters here:

1. The complaint and its photograph are stored and **committed**.
2. Only then do the models run.
3. The verdict is written in a second transaction.

The previous version opened a write transaction, ran DINOv2 and YOLO inside it
for several seconds, and committed at the end. On SQLite that held a
database-wide write lock for the whole inference, so a restaurant or courier
action in another tab could fail with "database is locked"; on Postgres it held
row locks far longer than necessary. Inference is slow and must not sit inside
a transaction.

A side benefit: if inference crashes, the complaint and its evidence still
exist and can be reprocessed, rather than being rolled back as if the customer
never complained.
"""
from __future__ import annotations

import io
import logging
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import List, Optional

from fastapi import HTTPException, status
from PIL import Image
from sqlalchemy.orm import Session

from backend.models.entities import (
    Complaint, ComplaintDecision, CustomerProfile, ModelInferenceResult,
    Order, OrderItem, User,
)
from backend.models.enums import (
    CaptureSource, ClosureReason, ComplaintStatus, DecisionStatus, FraudEventType,
)
from backend.core.observability import bind_complaint, stage
from backend.schemas.complaint import ComplaintCreate
from backend.services import (
    decision_engine, escalation_service, evidence_service, fraud_score_service,
    image_quality, settings_service, verification_pipeline,
)
from backend.services.refund_service import RefundPolicyViolation, execute_refund_transaction

logger = logging.getLogger(__name__)

# How a decision maps onto the complaint's own status.
_STATUS_FOR_DECISION = {
    DecisionStatus.APPROVED: ComplaintStatus.APPROVED,
    DecisionStatus.REJECTED: ComplaintStatus.REJECTED,
    DecisionStatus.GOODWILL: ComplaintStatus.GOODWILL_RESOLVED,
    DecisionStatus.ESCALATED: ComplaintStatus.ESCALATED,
    DecisionStatus.MANUAL_REVIEW: ComplaintStatus.MANUAL_REVIEW,
}


def generate_complaint_number() -> str:
    return f"CMP-{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4().hex[:4].upper()}"


def goodwill_used_recently(db: Session, customer_id: str) -> int:
    """Goodwill resolutions for this customer inside the rolling window.

    Without a cap, an unverifiable minor claim costs the customer nothing and
    can be repeated forever: an apology every time, and the restaurant bleeding
    a point each time for something nobody could check.
    """
    window_days = settings_service.get_int(db, settings_service.GOODWILL_WINDOW_DAYS, 30)
    since = datetime.utcnow() - timedelta(days=window_days)
    return (
        db.query(Complaint)
        .filter(
            Complaint.customer_id == customer_id,
            Complaint.status == ComplaintStatus.GOODWILL_RESOLVED.value,
            Complaint.created_at >= since,
        )
        .count()
    )


def claimed_classes_for(db: Session, order: Order, affected_order_item_id: Optional[str]) -> List[str]:
    """Which detector classes a complaint is about.

    Narrowing to the affected dish keeps the check honest: auditing every
    ingredient of every line would surface unrelated non-detections as
    findings.
    """
    if not affected_order_item_id:
        return []

    item = db.query(OrderItem).filter(OrderItem.id == affected_order_item_id).first()
    if item is None or item.menu_item is None:
        return []

    return [m.expected_ingredient_or_class for m in item.menu_item.detection_mappings]


class PhotoRejected(Exception):
    """The photograph cannot be used, but the complaint is not over.

    Raised before any complaint record exists. A blurry photo or a reused one
    is a problem with the *evidence*, not a verdict on the claim -- the
    customer gets another go, and nothing is written against them.
    """

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def precheck_photo(db: Session, file_bytes: bytes, original_filename: str) -> Image.Image:
    """Validate a photograph before a complaint is created from it.

    Returns the decoded image, or raises PhotoRejected.
    """
    try:
        image = Image.open(io.BytesIO(file_bytes)).convert("RGB")
    except Exception:
        raise PhotoRejected(
            "UNREADABLE",
            "That file could not be read as a photo. Please take it again.",
        )

    quality = image_quality.assess(image, db)
    if not quality.passed:
        raise PhotoRejected(
            quality.issues[0].code,
            quality.primary_message or "This photo could not be analysed.",
        )

    if settings_service.get_bool(db, settings_service.DUPLICATE_DETECTION_ENABLED, True):
        _, _, _, sha256 = evidence_service.prepare_image(file_bytes, original_filename)
        if evidence_service.find_duplicate_complaint_evidence(db, sha256) is not None:
            raise PhotoRejected(
                "DUPLICATE_EVIDENCE",
                "This photo has already been submitted with another complaint, so "
                "it cannot be used again. Please take a fresh one.",
            )

    return image


def submit_and_process_complaint(
    db: Session,
    customer_user: User,
    complaint_in: ComplaintCreate,
    file_bytes: bytes,
    original_filename: str,
    conversation=None,
    capture_source: str = CaptureSource.CAMERA.value,
) -> Complaint:
    profile = db.query(CustomerProfile).filter(
        CustomerProfile.user_id == customer_user.id
    ).first()
    if not profile:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Customer profile not found.")

    order = db.query(Order).filter(Order.id == complaint_in.order_id).first()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
    if order.customer_id != profile.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot file a complaint for another customer's order.",
        )
    allowed, blocked_reason = complaint_eligibility(db, order)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=blocked_reason
        )

    # The photograph is checked by precheck_photo before we get here, so a
    # complaint record is only ever created from evidence worth analysing.
    complaint_image = precheck_photo(db, file_bytes, original_filename)
    quality = image_quality.assess(complaint_image, db)

    # --- Create and commit the complaint before inference -------------------
    complaint = Complaint(
        complaint_number=generate_complaint_number(),
        order_id=order.id,
        customer_id=profile.id,
        conversation_id=conversation.id if conversation is not None else None,
        category=complaint_in.category,
        affected_order_item_id=complaint_in.affected_order_item_id,
        description=complaint_in.description,
        status=ComplaintStatus.PROCESSING.value,
        attempt_count=1,
    )
    db.add(complaint)
    db.flush()
    # The id exists only now. Everything logged for the rest of this request --
    # evidence, inference, decision, refund -- carries it from here.
    bind_complaint(complaint.id)

    evidence_service.record_complaint_evidence(
        db=db,
        complaint=complaint,
        order=order,
        file_bytes=file_bytes,
        original_filename=original_filename,
        attempt_number=1,
        capture_source=evidence_service.resolve_capture_source(db, capture_source),
        quality_report=quality.to_dict(),
    )
    db.commit()
    db.refresh(complaint)

    return _analyse_and_decide(
        db=db,
        complaint=complaint,
        order=order,
        profile=profile,
        customer_user=customer_user,
        complaint_image=complaint_image,
    )


def process_retry_photo(
    db: Session,
    customer_user: User,
    complaint: Complaint,
    file_bytes: bytes,
    original_filename: str,
    description: Optional[str] = None,
    capture_source: str = CaptureSource.CAMERA.value,
) -> Complaint:
    """The second photo on an existing complaint.

    Deliberately a second entry point rather than a flag on
    submit_and_process_complaint, because a retry must reuse the *same*
    complaint. Filing a fresh one would be blocked by complaint_eligibility
    anyway -- one complaint at a time per order -- and would also split the
    evidence and the transcript across two records, which is exactly what the
    admin reviewing an escalation needs kept together.

    See COMPLAINT_SYSTEM_DESIGN.md section 7.
    """
    profile = db.query(CustomerProfile).filter(
        CustomerProfile.user_id == customer_user.id
    ).first()
    if not profile or complaint.customer_id != profile.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot retry another customer's complaint.",
        )

    if complaint.status != ComplaintStatus.AWAITING_RETRY.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This complaint is not awaiting another photo.",
        )

    order = complaint.order
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Order not found."
        )

    # The same gate as the first attempt: a photo that cannot be analysed is a
    # problem with the evidence, and the duplicate check matters more here than
    # anywhere -- a retry must not become a way to resubmit the same image
    # until something passes.
    complaint_image = precheck_photo(db, file_bytes, original_filename)
    quality = image_quality.assess(complaint_image, db)

    complaint.attempt_count += 1
    # The customer may have realised their first description was unclear.
    if description:
        complaint.description = description
    complaint.status = ComplaintStatus.PROCESSING.value

    evidence_service.record_complaint_evidence(
        db=db,
        complaint=complaint,
        order=order,
        file_bytes=file_bytes,
        original_filename=original_filename,
        attempt_number=complaint.attempt_count,
        capture_source=evidence_service.resolve_capture_source(db, capture_source),
        quality_report=quality.to_dict(),
    )
    db.commit()
    db.refresh(complaint)

    return _analyse_and_decide(
        db=db,
        complaint=complaint,
        order=order,
        profile=profile,
        customer_user=customer_user,
        complaint_image=complaint_image,
    )


def _analyse_and_decide(
    db: Session,
    complaint: Complaint,
    order: Order,
    profile: CustomerProfile,
    customer_user: User,
    complaint_image,
) -> Complaint:
    """Run the models, decide, and record -- for any attempt.

    Shared by the first photo and a retry so the two cannot drift: a retry that
    scored differently from a first attempt would be a fraud vector, not a
    convenience.
    """
    # Bound again rather than relying on the caller: `process_retry_photo`
    # loads an existing complaint, so a retry would otherwise log under no id
    # at all. Setting it twice costs nothing.
    bind_complaint(complaint.id)

    # --- Inference, outside any transaction --------------------------------
    with stage("verification_pipeline",
               category=complaint.category,
               attempt=complaint.attempt_count) as span:
        outcome = verification_pipeline.run_verification(
            db=db,
            order=order,
            category=complaint.category,
            complaint_image=complaint_image,
            claimed_classes=claimed_classes_for(db, order, complaint.affected_order_item_id),
        )
        span["models_run"] = len(outcome.runs)
        span["succeeded"] = sum(1 for r in outcome.runs if r.status == "SUCCESS")

    for run in outcome.runs:
        db.add(ModelInferenceResult(
            complaint_id=complaint.id,
            model_name=run.model_name,
            model_version=run.model_version,
            status=run.status,
            duration_ms=Decimal(str(round(run.duration_ms, 2))),
            raw_detections=_jsonable(run.raw),
            summary_verdict=run.summary_verdict,
            confidence=Decimal(str(round(min(1.0, max(0.0, run.confidence)), 4))),
            similarity_score=(
                Decimal(str(round(float(run.similarity_score), 4)))
                if run.similarity_score is not None else None
            ),
            error_message=run.error_message,
        ))

    if outcome.status == "SCENE_MISMATCH":
        db.commit()
        complaint.scene_mismatch_count += 1
        return _close(
            db, complaint, ClosureReason.SCENE_MISMATCH,
            "This photo does not appear to show the package that was delivered "
            "for this order. Please take a photo of the actual delivery.",
            repeat=complaint.scene_mismatch_count > 1,
        )

    # --- Decide -------------------------------------------------------------
    goodwill_used = goodwill_used_recently(db, profile.id)
    decision = decision_engine.evaluate(
        db=db,
        outcome=outcome,
        order=order,
        customer_trust=Decimal(profile.fraud_score),
        goodwill_used=goodwill_used,
    )
    # The ceiling on an automated payout. One call site, at the boundary
    # between deciding and acting, rather than inside each of the engine's ten
    # return paths. Admin overrides are deliberately not capped.
    decision = decision_engine.apply_refund_cap(
        db, decision, Decimal(order.total_amount)
    )

    db.add(ComplaintDecision(
        complaint_id=complaint.id,
        decision=decision.status.value,
        recommended_refund_amount=decision.refund_amount,
        confidence_score=Decimal(str(round(min(1.0, max(0.0, decision.confidence)), 4))),
        explanation=decision.explanation,
        is_automated=True,
        decided_at=datetime.utcnow(),
    ))

    complaint.claim_magnitude = decision.magnitude.value if decision.magnitude else None

    # --- Is this rejection final, or does a retry remain? ------------------
    #
    # A rejection means the models were *confident* and the evidence
    # contradicted the claim. The customer still gets one more photo, because
    # the commonest reason a genuine claim fails is a poor photograph, and
    # another attempt is far cheaper than a human review.
    #
    # Crucially the trust penalty is NOT written yet. A non-final rejection is
    # an intermediate state, not an outcome -- penalising it would charge a
    # customer -18 for a claim that the second photo may well prove correct.
    # The zero-delta RETRY_OFFERED row keeps the append-only ledger complete
    # without moving anyone's score, exactly as PENDING_REVIEW does for an
    # escalation.
    max_attempts = settings_service.get_int(
        db, settings_service.MAX_RETRIES_BEFORE_ESCALATION, 2
    )
    retry_available = (
        decision.status == DecisionStatus.REJECTED
        and complaint.attempt_count < max_attempts
    )

    if retry_available:
        complaint.status = ComplaintStatus.AWAITING_RETRY.value
        fraud_score_service.record_outcome(
            db=db,
            event_type=FraudEventType.RETRY_OFFERED,
            reason=(
                f"Complaint {complaint.complaint_number}: rejected on attempt "
                f"{complaint.attempt_count} of {max_attempts}; another photo offered."
            ),
            customer_id=profile.id,
            delivery_partner_id=order.delivery_partner_id,
            restaurant_id=order.restaurant_id,
            complaint_id=complaint.id,
            order_id=order.id,
        )
        db.commit()
        db.refresh(complaint)
        return complaint

    complaint.status = _STATUS_FOR_DECISION[decision.status].value

    # A confident rejection is terminal, but not necessarily final: stake and
    # standing decide whether it may still reach a person. Frozen here rather
    # than computed on read, because the customer is about to be *told* whether
    # the route is open and that promise must not move with their score.
    if decision.status == DecisionStatus.REJECTED:
        eligible, why = escalation_service.assess_eligibility(
            db, complaint, decision, Decimal(profile.fraud_score)
        )
        complaint.human_review_eligible = eligible
        logger.info(
            "Human review %s for %s: %s",
            "available" if eligible else "not offered", complaint.complaint_number, why,
        )

    event_type = fraud_score_service.event_type_for_decision(
        decision, complaint.category, goodwill_used
    )
    customer_delta_override = new_account_override(db, profile.id, event_type)
    if customer_delta_override is not None:
        logger.info(
            "New-account penalty applied to %s: delta %s",
            complaint.complaint_number, customer_delta_override,
        )

    # One ledger row per party, whatever the outcome -- including the zeroes.
    # An escalation writes PENDING_REVIEW with no movement: a complaint waiting
    # on a person must not shift anyone's score.
    fraud_score_service.record_outcome(
        db=db,
        event_type=event_type,
        reason=f"Complaint {complaint.complaint_number}: {decision.status.value}.",
        customer_id=profile.id,
        delivery_partner_id=order.delivery_partner_id,
        restaurant_id=order.restaurant_id,
        complaint_id=complaint.id,
        order_id=order.id,
        customer_delta_override=customer_delta_override,
    )

    db.commit()

    # --- Refund, in its own transaction ------------------------------------
    if decision.status == DecisionStatus.APPROVED and decision.refund_amount > Decimal("0.00"):
        try:
            execute_refund_transaction(
                db=db,
                order_id=order.id,
                complaint_id=complaint.id,
                requested_amount=decision.refund_amount,
                reason=f"Automated AI approval: {decision.explanation[:120]}",
                actor=customer_user,
                idempotency_key=f"auto-refund-{complaint.id}",
                # The package chain's attribution, carried through to the money
                # ledger. The same value already drives the trust event above;
                # recording it here is what makes charging the refund back to
                # the responsible party answerable later.
                fault_party=decision.fault,
            )
            complaint.status = ComplaintStatus.RESOLVED.value
        except RefundPolicyViolation as violation:
            logger.info("Refund blocked for %s: %s", complaint.complaint_number, violation.message)
            complaint.status = ComplaintStatus.APPROVED.value
        db.commit()

    db.refresh(complaint)
    return complaint


def _close(
    db: Session,
    complaint: Complaint,
    reason: ClosureReason,
    message: str,
    repeat: bool = False,
) -> Complaint:
    """End a complaint without a human and without a model verdict."""
    complaint.status = ComplaintStatus.CLOSED.value
    complaint.closure_reason = reason.value

    order = complaint.order
    fraud_score_service.record_outcome(
        db=db,
        event_type=fraud_score_service.event_type_for_closure(reason, repeat),
        reason=f"Complaint {complaint.complaint_number} closed: {reason.value}.",
        customer_id=complaint.customer_id,
        delivery_partner_id=order.delivery_partner_id if order else None,
        restaurant_id=order.restaurant_id if order else None,
        complaint_id=complaint.id,
        order_id=complaint.order_id,
    )

    db.add(ComplaintDecision(
        complaint_id=complaint.id,
        decision=DecisionStatus.REJECTED.value,
        recommended_refund_amount=Decimal("0.00"),
        confidence_score=Decimal("0.0000"),
        explanation=message,
        is_automated=True,
        decided_at=datetime.utcnow(),
    ))
    db.commit()
    db.refresh(complaint)
    return complaint


def close_expired_retry(db: Session, conversation) -> Optional[Complaint]:
    """Close a retry whose capture window ran out.

    Design doc section 5 says a missed window "kills the entire complaint", and
    for a *first* attempt that is automatic -- no complaint exists yet, because
    the record is only created after `precheck_photo` succeeds. On a **retry**
    the complaint already exists and sits in `AWAITING_RETRY`, so abandoning the
    conversation alone left it open forever:

    * `AWAITING_RETRY` is in `OPEN_STATUSES`, so `complaint_eligibility` refused
      every further complaint on that order with "still being checked" -- which
      was also untrue, since nothing was being checked.
    * The conversation was `ABANDONED`, so no further photo could be submitted
      to it either. Nothing expires an `AWAITING_RETRY` complaint, so the order
      was bricked permanently with no route out for the customer or an admin.

    Closing it here reuses `_close`, which writes the `COMPLAINT_ABANDONED`
    ledger row (-2) that section 5 already specified for an abandoned
    conversation. Returns the complaint it closed, or None if the expiry
    happened on a first attempt and there was nothing to close.
    """
    pending = next(
        (
            complaint for complaint in conversation.complaints
            if complaint.status == ComplaintStatus.AWAITING_RETRY.value
        ),
        None,
    )
    if pending is None:
        return None

    return _close(
        db,
        pending,
        ClosureReason.TIMER_EXPIRED,
        "The time to take the second photo ran out, so this complaint was "
        "closed. You can raise a new one on this order whenever you are ready.",
    )


def _jsonable(raw: dict) -> dict:
    """Strip anything that will not serialise into a JSON column."""
    out = {}
    for key, value in (raw or {}).items():
        if isinstance(value, (str, int, float, bool)) or value is None:
            out[key] = value
        elif isinstance(value, (list, dict)):
            try:
                import json
                json.dumps(value)
                out[key] = value
            except (TypeError, ValueError):
                continue
    return out


# ---------------------------------------------------------------------------
# Eligibility
# ---------------------------------------------------------------------------

# Complaints that have not finished. A second one cannot be opened while one of
# these is still in flight.
OPEN_STATUSES = (
    ComplaintStatus.PENDING.value,
    ComplaintStatus.PROCESSING.value,
    # Rejected once with a retry still available. Open on purpose: without
    # this, a customer could abandon the retry and file a *fresh* complaint on
    # the same order, which would both bypass the two-attempt limit and leave
    # the evidence split across two records.
    ComplaintStatus.AWAITING_RETRY.value,
    ComplaintStatus.ESCALATED.value,
    ComplaintStatus.MANUAL_REVIEW.value,
)


def new_account_override(
    db: Session, customer_id: str, event_type: FraudEventType
) -> Optional[Decimal]:
    """A heavier penalty for a new account's first *unprovable* payout.

    Returns the delta to use instead of the table value, or None to use the
    table value.

    Not a punishment for being new -- the claim is paid in full either way, and
    an honest newcomer is served immediately with no human in the loop. It is
    arithmetic. At the table value of -20 a fresh account at 100 lands on 80,
    still above the 70 auto-approve floor, so it could collect a *second*
    unprovable payout and only be refused on the third. A new account therefore
    got two free payouts, which is what makes "they will just make a new
    account" a real objection rather than a theoretical one.

    The larger penalty makes one payout per account the limit. The way back is
    clean orders at +1 each -- and `score_refresh_service` deliberately will
    not hand that back on a timer alone, or this would be decorative.

    Only applies to UNVERIFIABLE_MAJOR_PAID: the payout made on nothing but the
    customer's word. Positive evidence never reaches here, and a goodwill or
    proven-false outcome is already weighted correctly.
    """
    if event_type != FraudEventType.UNVERIFIABLE_MAJOR_PAID:
        return None

    established_at = settings_service.get_int(
        db, settings_service.MIN_ORDERS_FOR_ESTABLISHED, 3
    )
    delivered = (
        db.query(Order)
        .filter(Order.customer_id == customer_id, Order.status == "DELIVERED")
        .count()
    )
    if delivered >= established_at:
        return None

    return Decimal(str(settings_service.get_float(
        db, settings_service.UNVERIFIABLE_NEW_ACCOUNT_PENALTY, -35.0
    )))


def _velocity_block(db: Session, customer_id: str) -> Optional[str]:
    """Whether this customer has filed too many claims too quickly.

    **Only claims that were not upheld count.** A customer with four genuinely
    faulty orders in a week has a restaurant problem, not a fraud problem, and
    capping them would punish the victim of bad service -- so APPROVED,
    RESOLVED and GOODWILL_RESOLVED complaints are excluded from the tally.
    What remains is rejected claims, claims closed without a verdict, and
    claims still in flight; the last of those are counted so that the cap
    cannot be outrun by filing faster than it can be decided.

    This is a backstop, not the primary mechanism. Design doc section 7 is
    explicit that repetition is handled by the trust ledger (-18 per disproved
    claim), and that remains true: this only closes the window in which a
    customer between 100 and the High Risk floor at 50 could file without any
    limit at all.
    """
    cap = settings_service.get_int(db, settings_service.COMPLAINT_VELOCITY_CAP, 3)
    if cap <= 0:
        return None

    days = settings_service.get_int(db, settings_service.COMPLAINT_VELOCITY_DAYS, 7)
    since = datetime.utcnow() - timedelta(days=days)

    upheld = (
        ComplaintStatus.APPROVED.value,
        ComplaintStatus.RESOLVED.value,
        ComplaintStatus.GOODWILL_RESOLVED.value,
    )
    recent = (
        db.query(Complaint)
        .filter(
            Complaint.customer_id == customer_id,
            Complaint.created_at >= since,
            Complaint.status.notin_(upheld),
        )
        .count()
    )
    if recent < cap:
        return None

    return (
        f"You have raised {recent} reports in the last {days} days, which is "
        f"the current limit. Our team is reviewing your account and you can "
        f"report another order after that period."
    )


def complaint_eligibility(db: Session, order: Order) -> tuple[bool, Optional[str]]:
    """Whether another complaint may be raised on this order, and why not.

    Four gates:

    * The order must have been delivered.
    * **No refund may already have been paid.** Rule A allows one refund per
      order. Checking only for *remaining balance* is too weak: refunding a
      280 rupee item from a 310 rupee order leaves 30 rupees of delivery fee,
      so the order would stay open to another claim over the postage. One
      order, one refund.
    * Nothing may already be open. One complaint at a time per order keeps the
      trust ledger and the refund arithmetic from racing each other.
    * **The customer must be under the cross-order velocity cap.** The three
      gates above are all per-order; this one is per-customer. See
      `_velocity_block`.
    """
    if order.status != "DELIVERED":
        return False, "You can raise a complaint once this order has been delivered."

    blocked = _velocity_block(db, order.customer_id)
    if blocked:
        return False, blocked

    already_refunded = Decimal(order.refunded_amount)
    if already_refunded > Decimal("0.00"):
        return False, (
            f"This order has already been refunded (₹{already_refunded:.2f}), "
            f"so no further complaint can be raised against it."
        )

    open_complaint = (
        db.query(Complaint)
        .filter(Complaint.order_id == order.id, Complaint.status.in_(OPEN_STATUSES))
        .first()
    )
    if open_complaint is not None:
        if open_complaint.status in (
            ComplaintStatus.ESCALATED.value, ComplaintStatus.MANUAL_REVIEW.value
        ):
            return False, (
                f"Complaint {open_complaint.complaint_number} is with our team. "
                f"You can raise another once they have replied."
            )
        return False, (
            f"Complaint {open_complaint.complaint_number} is still being checked."
        )

    return True, None
