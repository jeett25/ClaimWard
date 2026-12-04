from typing import List, Optional
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form
from sqlalchemy.orm import Session

from backend.database.session import get_db
from backend.models.entities import (
    Restaurant, MenuItem, Order, OrderItem, CustomerProfile, Complaint,
    ComplaintEvidence, ModelInferenceResult, ComplaintDecision
)
from backend.models.enums import UserRole, ComplaintStatus, ConversationStatus
from backend.schemas.customer import RestaurantOut, MenuItemOut, OrderCreate, OrderOut, OrderItemOut
from backend.schemas.complaint import ComplaintCreate, ComplaintOut, ComplaintEvidenceOut, ModelInferenceOut, ComplaintDecisionOut
from backend.api.deps import require_roles, get_current_user
from backend.services.order_service import create_order
from backend.services.complaint_service import PhotoRejected, submit_and_process_complaint
from backend.services import escalation_service, evidence_report, settings_service

router = APIRouter(prefix="/customer", tags=["Customer"])

@router.get("/restaurants", response_model=List[RestaurantOut])
def list_restaurants(db: Session = Depends(get_db)):
    restaurants = db.query(Restaurant).filter(Restaurant.is_active == True).all()
    return restaurants

@router.get("/restaurants/{restaurant_id}", response_model=RestaurantOut)
def get_restaurant_detail(restaurant_id: str, db: Session = Depends(get_db)):
    restaurant = db.query(Restaurant).filter(
        Restaurant.id == restaurant_id, Restaurant.is_active == True
    ).first()
    if not restaurant:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    
    # Eager load menu items
    menu_items = db.query(MenuItem).filter(
        MenuItem.restaurant_id == restaurant.id,
        MenuItem.is_available == True,
        MenuItem.is_archived == False
    ).all()
    
    res_dict = {
        "id": restaurant.id,
        "name": restaurant.name,
        "description": restaurant.description,
        "cuisine_type": restaurant.cuisine_type,
        "address": restaurant.address,
        "rating": restaurant.rating,
        "image_url": restaurant.image_url,
        "menu_items": [format_menu_item_out(item) for item in menu_items]
    }
    return res_dict


def format_menu_item_out(item: MenuItem) -> dict:
    """Menu item for the customer, including what can be left out of it."""
    mappings = sorted(
        item.detection_mappings,
        key=lambda m: (not m.is_primary, m.expected_ingredient_or_class),
    )
    return {
        "id": item.id,
        "restaurant_id": item.restaurant_id,
        "name": item.name,
        "description": item.description,
        "price": item.price,
        "category": item.category,
        "image_url": item.image_url,
        "is_available": item.is_available,
        # The whole recipe, primary ingredient first, so an edit made in the
        # restaurant console is visible on the ordering page immediately.
        "ingredients": [
            {
                "name": m.expected_ingredient_or_class,
                "measurement": m.measurement,
                "expected_count": m.min_expected_count,
                "is_primary": m.is_primary,
                "is_removable": m.is_removable,
            }
            for m in mappings
        ],
        "removable_ingredients": [
            {"name": m.expected_ingredient_or_class}
            for m in sorted(
                item.detection_mappings,
                key=lambda m: m.expected_ingredient_or_class,
            )
            if m.is_removable
        ],
    }

@router.post("/orders", response_model=OrderOut)
def place_order(
    order_in: OrderCreate,
    current_user = Depends(require_roles([UserRole.CUSTOMER.value])),
    db: Session = Depends(get_db)
):
    order = create_order(db=db, customer_user=current_user, order_in=order_in)
    return format_order_out(order, db)

@router.get("/orders", response_model=List[OrderOut])
def list_my_orders(
    current_user = Depends(require_roles([UserRole.CUSTOMER.value])),
    db: Session = Depends(get_db)
):
    profile = db.query(CustomerProfile).filter(CustomerProfile.user_id == current_user.id).first()
    if not profile:
        return []
    orders = db.query(Order).filter(Order.customer_id == profile.id).order_by(Order.created_at.desc()).all()
    return [format_order_out(o, db) for o in orders]

@router.get("/orders/{order_id}", response_model=OrderOut)
def get_order_detail(
    order_id: str,
    current_user = Depends(require_roles([UserRole.CUSTOMER.value])),
    db: Session = Depends(get_db)
):
    profile = db.query(CustomerProfile).filter(CustomerProfile.user_id == current_user.id).first()
    order = db.query(Order).filter(Order.id == order_id, Order.customer_id == profile.id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found or does not belong to you.")
    return format_order_out(order, db)

@router.post("/complaints", response_model=ComplaintOut)
async def submit_complaint(
    order_id: str = Form(...),
    category: str = Form(...),
    description: str = Form(...),
    affected_order_item_id: Optional[str] = Form(None),
    photo: UploadFile = File(...),
    current_user = Depends(require_roles([UserRole.CUSTOMER.value])),
    db: Session = Depends(get_db)
):
    file_bytes = await photo.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Photo evidence is required for complaint submission.")

    complaint_in = ComplaintCreate(
        order_id=order_id,
        category=category,
        description=description,
        affected_order_item_id=affected_order_item_id if affected_order_item_id and affected_order_item_id != "null" else None
    )

    # The chat offers a retake; this endpoint has no conversation to return to,
    # so an unusable photograph is reported plainly instead of surfacing as a
    # 500 from an uncaught exception.
    try:
        complaint = submit_and_process_complaint(
            db=db,
            customer_user=current_user,
            complaint_in=complaint_in,
            file_bytes=file_bytes,
            original_filename=photo.filename or "evidence.jpg"
        )
    except PhotoRejected as rejected:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=rejected.message,
        )

    return format_complaint_out(complaint, db)

@router.get("/complaints", response_model=List[ComplaintOut])
def list_my_complaints(
    current_user = Depends(require_roles([UserRole.CUSTOMER.value])),
    db: Session = Depends(get_db)
):
    profile = db.query(CustomerProfile).filter(CustomerProfile.user_id == current_user.id).first()
    if not profile:
        return []
    complaints = db.query(Complaint).filter(Complaint.customer_id == profile.id).order_by(Complaint.created_at.desc()).all()
    return [format_complaint_out(c, db) for c in complaints]

@router.get("/complaints/{complaint_id}", response_model=ComplaintOut)
def get_complaint_detail(
    complaint_id: str,
    current_user = Depends(require_roles([UserRole.CUSTOMER.value])),
    db: Session = Depends(get_db)
):
    profile = db.query(CustomerProfile).filter(CustomerProfile.user_id == current_user.id).first()
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id, Complaint.customer_id == profile.id).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    return format_complaint_out(complaint, db)

@router.post("/complaints/{complaint_id}/request-review", response_model=ComplaintOut)
def request_human_review(
    complaint_id: str,
    current_user = Depends(require_roles([UserRole.CUSTOMER.value])),
    db: Session = Depends(get_db)
):
    """Ask for a person to look at a rejected complaint.

    Eligibility was decided when the complaint was rejected, on stake and
    standing, and is enforced here rather than merely hidden in the UI -- the
    frontend not showing a button is not a rule.

    A refusal returns 400 with a sentence fit to show the customer. Section 7's
    pattern throughout is that a blocked route explains itself instead of
    presenting a dead control.
    """
    profile = db.query(CustomerProfile).filter(
        CustomerProfile.user_id == current_user.id
    ).first()
    complaint = db.query(Complaint).filter(
        Complaint.id == complaint_id, Complaint.customer_id == profile.id
    ).first()
    if not complaint:
        raise HTTPException(status_code=404, detail="Complaint not found.")

    try:
        complaint = escalation_service.request_human_review(db, complaint, current_user.id)
    except escalation_service.HumanReviewUnavailable as unavailable:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=unavailable.message
        )

    return format_complaint_out(complaint, db)


def format_order_out(order: Order, db: Session) -> dict:
    return {
        "id": order.id,
        "order_number": order.order_number,
        "restaurant_id": order.restaurant_id,
        "restaurant_name": order.restaurant.name if order.restaurant else "Restaurant",
        "status": order.status,
        "subtotal": order.subtotal,
        "delivery_fee": order.delivery_fee,
        "total_amount": order.total_amount,
        "refundable_amount": order.refundable_amount,
        "refunded_amount": order.refunded_amount,
        "delivery_address": order.delivery_address,
        "special_instructions": order.special_instructions,
        "placed_at": order.placed_at,
        "dispatched_at": order.dispatched_at,
        "delivered_at": order.delivered_at,
        "items": [
            {
                "id": it.id,
                "menu_item_id": it.menu_item_id,
                "item_name": it.item_name,
                "item_price": it.item_price,
                "quantity": it.quantity,
                "subtotal": it.subtotal,
                "excluded_ingredients": [
                    e.excluded_ingredient_or_class for e in it.exclusions
                ],
            } for it in order.items
        ],
        **_complaint_state(order, db),
    }


def _complaint_state(order: Order, db: Session) -> dict:
    """Whether the complaint button should be offered, and the reason if not.

    Also whether there is a retry to go back to. A complaint rejected once sits
    in `AWAITING_RETRY` with one photo attempt left, and that status is
    deliberately *open*, so `complaint_eligibility` blocks a new complaint while
    it stands. Without a route back, a customer who closed the assistant was
    told their complaint was "still being checked" and could neither finish it
    nor file another.

    The conversation must still be ACTIVE to be resumable: `submit_photo`
    refuses an abandoned one, so offering it would be a dead control -- and
    section 7's rule throughout is that a blocked route explains itself rather
    than presenting a button that fails.
    """
    from backend.services.complaint_service import complaint_eligibility

    allowed, reason = complaint_eligibility(db, order)

    resume_conversation_id = None
    resume_complaint_number = None
    if not allowed:
        pending_retry = (
            db.query(Complaint)
            .filter(
                Complaint.order_id == order.id,
                Complaint.status == ComplaintStatus.AWAITING_RETRY.value,
            )
            .first()
        )
        if (
            pending_retry is not None
            and pending_retry.conversation is not None
            and pending_retry.conversation.status == ConversationStatus.ACTIVE.value
        ):
            resume_conversation_id = pending_retry.conversation_id
            resume_complaint_number = pending_retry.complaint_number

    return {
        "can_complain": allowed,
        "complaint_block_reason": reason,
        "refundable_remaining": (
            Decimal(order.refundable_amount) - Decimal(order.refunded_amount)
        ),
        "resume_conversation_id": resume_conversation_id,
        "resume_complaint_number": resume_complaint_number,
    }

def format_complaint_out(c: Complaint, db: Session) -> dict:
    ev_items = [
        ComplaintEvidenceOut(
            id=ev.id,
            file_name=ev.file_name,
            file_size=ev.file_size,
            mime_type=ev.mime_type,
            created_at=ev.created_at,
            url=f"/api/storage/{ev.storage_path}"
        ) for ev in c.evidence_items
    ]

    inf_items = [
        ModelInferenceOut(
            id=inf.id,
            model_name=inf.model_name,
            status=inf.status,
            duration_ms=inf.duration_ms,
            summary_verdict=inf.summary_verdict,
            confidence=inf.confidence,
            similarity_score=inf.similarity_score,
            raw_detections=inf.raw_detections,
            created_at=inf.created_at
        ) for inf in c.inference_results
    ]

    dec_items = [
        ComplaintDecisionOut(
            id=d.id,
            decision=d.decision,
            recommended_refund_amount=d.recommended_refund_amount,
            confidence_score=d.confidence_score,
            explanation=d.explanation,
            is_automated=d.is_automated,
            override_reason=d.override_reason,
            decided_at=d.decided_at
        ) for d in c.decisions
    ]

    latest_dec = dec_items[-1] if dec_items else None
    total_refund = sum((tx.amount for tx in c.refund_transactions), Decimal("0.00"))

    return {
        "id": c.id,
        "complaint_number": c.complaint_number,
        "order_id": c.order_id,
        "order_number": c.order.order_number if c.order else "N/A",
        "customer_id": c.customer_id,
        "category": c.category,
        "affected_order_item_id": c.affected_order_item_id,
        "affected_item_name": c.affected_order_item.item_name if c.affected_order_item else None,
        "description": c.description,
        "status": c.status,
        "created_at": c.created_at,
        "evidence_items": ev_items,
        "inference_results": inf_items,
        "decisions": dec_items,
        "latest_decision": latest_dec,
        "refund_amount": total_refund,
        "attempt_count": c.attempt_count,
        "human_review_eligible": bool(c.human_review_eligible),
        "human_review_requested": c.human_review_requested_at is not None,
        # Offered only where the ladder has genuinely ended: a rejection that
        # is not eligible for a person and has not already been sent to one.
        # Returns None when no address is configured, because an unmonitored
        # address is a promise that will be broken.
        "grievance_note": (
            escalation_service.grievance_sentence(db)
            if c.status == ComplaintStatus.REJECTED.value
            and not c.human_review_eligible
            else None
        ),
    }


@router.get("/complaints/{complaint_id}/evidence")
def get_complaint_evidence(
    complaint_id: str,
    current_user = Depends(require_roles([UserRole.CUSTOMER.value])),
    db: Session = Depends(get_db)
):
    """Why this customer's complaint was decided the way it was.

    The plain-language reasoning is always returned: a decision a customer
    cannot understand is indistinguishable from an arbitrary one.

    The visual evidence behind it -- annotated detections, the photo chain, the
    package comparison -- is returned only when `visual_evidence_enabled` is
    set. On for a demonstration, off in production, where showing a customer
    exactly what the detector keys on is an invitation to game it.
    """
    profile = db.query(CustomerProfile).filter(
        CustomerProfile.user_id == current_user.id
    ).first()
    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()

    if complaint is None or profile is None or complaint.customer_id != profile.id:
        raise HTTPException(status_code=404, detail="Complaint not found.")

    return evidence_report.build(
        db=db,
        complaint=complaint,
        include_visual=settings_service.get_bool(
            db, settings_service.VISUAL_EVIDENCE_ENABLED, default=False
        ),
        include_transcript=False,
    )
