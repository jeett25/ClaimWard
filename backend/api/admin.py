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
    RefundTransaction, AdminAuditLog, User, OrderEvidence, ComplaintEvidence
)
from backend.models.enums import UserRole, ComplaintStatus, DecisionStatus, RefundStatus
from backend.schemas.admin import (
    AdminMetricsOut, ComplaintOverrideRequest, RefundTransactionOut, AdminAuditLogOut
)
from backend.schemas.complaint import ComplaintOut
from backend.schemas.customer import OrderOut
from backend.api.deps import require_roles
from backend.api.customer import format_complaint_out, format_order_out
from backend.services.refund_service import execute_refund_transaction, RefundPolicyViolation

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
                idempotency_key=idempotency_key
            )
            complaint.status = ComplaintStatus.RESOLVED.value
        except RefundPolicyViolation as rpv:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=rpv.message)

    # 4. Audit Log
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
