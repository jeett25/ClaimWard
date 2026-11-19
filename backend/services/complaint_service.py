import uuid
import io
from datetime import datetime
from decimal import Decimal
from typing import Optional, List, Dict, Any
from PIL import Image
from sqlalchemy.orm import Session
from fastapi import HTTPException, status

from backend.models.entities import (
    Complaint, ComplaintEvidence, ModelInferenceResult, ComplaintDecision,
    Order, OrderItem, CustomerProfile, OrderEvidence, MenuItemDetectionMapping, User
)
from backend.models.enums import (
    ComplaintCategory, ComplaintStatus, DecisionStatus, EvidenceType, UserRole
)
from backend.schemas.complaint import ComplaintCreate
from backend.ai_adapters.model_registry import ModelRegistry
from backend.services.evidence_service import sanitize_and_store_image
from backend.services.decision_engine import evaluate_complaint_decision
from backend.services.refund_service import execute_refund_transaction, RefundPolicyViolation
from backend.core.config import settings

def generate_complaint_number() -> str:
    now = datetime.utcnow()
    rand_hex = uuid.uuid4().hex[:4].upper()
    return f"CMP-{now.strftime('%Y%m%d')}-{rand_hex}"

def submit_and_process_complaint(
    db: Session,
    customer_user: User,
    complaint_in: ComplaintCreate,
    file_bytes: bytes,
    original_filename: str
) -> Complaint:
    customer_profile = db.query(CustomerProfile).filter(CustomerProfile.user_id == customer_user.id).first()
    if not customer_profile:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Customer profile not found.")

    order = db.query(Order).filter(Order.id == complaint_in.order_id).first()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")

    if order.customer_id != customer_profile.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot file a complaint for another customer's order.")

    if order.status != "DELIVERED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Complaints can only be submitted for delivered orders (current status: {order.status})."
        )

    # 1. Create Complaint
    complaint = Complaint(
        complaint_number=generate_complaint_number(),
        order_id=order.id,
        customer_id=customer_profile.id,
        category=complaint_in.category,
        affected_order_item_id=complaint_in.affected_order_item_id,
        description=complaint_in.description,
        status=ComplaintStatus.PROCESSING.value
    )
    db.add(complaint)
    db.flush()

    # 2. Store Customer Complaint Evidence
    rel_path, secure_name, mime, size, sha256 = sanitize_and_store_image(
        file_bytes, original_filename, target_subdir="evidence"
    )
    evidence = ComplaintEvidence(
        complaint_id=complaint.id,
        storage_path=rel_path,
        file_name=secure_name,
        mime_type=mime,
        file_size=size,
        sha256_hash=sha256
    )
    db.add(evidence)
    db.flush()

    # 3. Open complaint image for AI inference
    try:
        complaint_img = Image.open(io.BytesIO(file_bytes)).convert("RGB")
    except Exception as e:
        complaint.status = ComplaintStatus.MANUAL_REVIEW.value
        db.commit()
        db.refresh(complaint)
        return complaint

    # 4. Route to designated AI model
    registry = ModelRegistry.get_instance()
    try:
        adapter = registry.get_adapter_for_category(complaint.category)
    except Exception as e:
        complaint.status = ComplaintStatus.MANUAL_REVIEW.value
        db.commit()
        return complaint

    # Gather context parameters
    inference_result_dict = {}
    affected_item_price = None
    affected_item_qty = 1

    if complaint.affected_order_item_id:
        affected_item = db.query(OrderItem).filter(OrderItem.id == complaint.affected_order_item_id).first()
        if affected_item:
            affected_item_price = affected_item.item_price
            affected_item_qty = affected_item.quantity

    try:
        if complaint.category in [
            ComplaintCategory.MISSING_FOOD_ITEM.value,
            ComplaintCategory.INCORRECT_FOOD_ITEM.value,
            ComplaintCategory.QUANTITY_SHORTAGE.value
        ]:
            # Load expected items and detection mappings
            expected_items = []
            for item in order.items:
                mappings = db.query(MenuItemDetectionMapping).filter(
                    MenuItemDetectionMapping.menu_item_id == item.menu_item_id
                ).all()
                exp_classes = [m.expected_ingredient_or_class for m in mappings]
                expected_items.append({
                    "item_name": item.item_name,
                    "quantity": item.quantity,
                    "expected_classes": exp_classes,
                    "price": float(item.item_price)
                })

            inference_result_dict = adapter.verify(
                image=complaint_img,
                expected_items=expected_items,
                complaint_category=complaint.category
            )

        elif complaint.category == ComplaintCategory.DAMAGED_PACKAGING.value:
            # Package verification requires reference image (restaurant dispatch photo)
            dispatch_ev = db.query(OrderEvidence).filter(
                OrderEvidence.order_id == order.id,
                OrderEvidence.evidence_type == EvidenceType.RESTAURANT_DISPATCH.value
            ).first()

            if not dispatch_ev:
                inference_result_dict = {
                    "status": "FAILED",
                    "error_message": "Reference dispatch photograph not found for comparison."
                }
            else:
                ref_path = settings.STORAGE_DIR / dispatch_ev.storage_path
                if not ref_path.exists():
                    inference_result_dict = {
                        "status": "FAILED",
                        "error_message": "Reference image file missing from storage."
                    }
                else:
                    ref_img = Image.open(ref_path).convert("RGB")
                    inference_result_dict = adapter.verify(
                        reference_image=ref_img,
                        complaint_image=complaint_img
                    )

        elif complaint.category == ComplaintCategory.FOOD_SPILLAGE.value:
            inference_result_dict = adapter.verify(image=complaint_img)

        elif complaint.category == ComplaintCategory.FOREIGN_OBJECT.value:
            inference_result_dict = adapter.verify(image=complaint_img)

    except Exception as exc:
        inference_result_dict = {
            "status": "FAILED",
            "error_message": f"Inference exception: {str(exc)}"
        }

    # 5. Persist ModelInferenceResult
    duration = Decimal(str(round(inference_result_dict.get("duration_ms", 0.0), 2)))
    conf = Decimal(str(round(float(inference_result_dict.get("confidence", 0.0)), 4)))
    sim_score = (
        Decimal(str(round(float(inference_result_dict["similarity_score"]), 4)))
        if "similarity_score" in inference_result_dict and inference_result_dict["similarity_score"] is not None
        else None
    )

    db_inf = ModelInferenceResult(
        complaint_id=complaint.id,
        model_name=adapter.model_name,
        model_version=adapter.model_version,
        status=inference_result_dict.get("status", "FAILED"),
        duration_ms=duration,
        raw_detections=inference_result_dict.get("detections"),
        summary_verdict=inference_result_dict.get("summary_verdict", "INCONCLUSIVE"),
        confidence=conf,
        similarity_score=sim_score,
        error_message=inference_result_dict.get("error_message")
    )
    db.add(db_inf)
    db.flush()

    # 6. Evaluate via Decision Engine
    dec_status, rec_refund, explanation, dec_conf = evaluate_complaint_decision(
        category=complaint.category,
        inference_result=inference_result_dict,
        order_total=order.total_amount,
        affected_item_price=affected_item_price,
        affected_item_quantity=affected_item_qty
    )

    decision_record = ComplaintDecision(
        complaint_id=complaint.id,
        decision=dec_status.value,
        recommended_refund_amount=rec_refund,
        confidence_score=Decimal(str(round(dec_conf, 4))),
        explanation=explanation,
        is_automated=True,
        decided_at=datetime.utcnow()
    )
    db.add(decision_record)

    # 7. Update complaint status
    complaint.status = dec_status.value

    # 8. If approved and refund > 0, attempt transactional refund execution
    if dec_status == DecisionStatus.APPROVED and rec_refund > Decimal("0.00"):
        try:
            idempotency_key = f"auto-refund-{complaint.id}"
            tx, refunded = execute_refund_transaction(
                db=db,
                order_id=order.id,
                complaint_id=complaint.id,
                requested_amount=rec_refund,
                reason=f"Automated AI Approval: {explanation[:100]}",
                actor=customer_user,
                idempotency_key=idempotency_key
            )
            complaint.status = ComplaintStatus.RESOLVED.value
        except RefundPolicyViolation as rpv:
            # Invariant check prevented refund (e.g. already fully refunded)
            # Complaint decision is updated to reflect refund limitation
            decision_record.explanation += f" [Refund policy note: {rpv.message}]"
            complaint.status = ComplaintStatus.APPROVED.value

    db.commit()
    db.refresh(complaint)
    return complaint
