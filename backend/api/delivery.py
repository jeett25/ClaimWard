from typing import List
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.database.session import get_db
from backend.models.entities import (
    Order, DeliveryPartnerProfile, OrderEvidence, User
)
from backend.models.enums import UserRole, OrderStatus, EvidenceType, CaptureSource
from backend.schemas.delivery import DeliveryOrderOut
from backend.api.deps import require_roles
from backend.services.order_service import delivery_accept_order, delivery_update_order_status
from backend.services.evidence_service import record_order_evidence, resolve_capture_source
from backend.services import storage_service

router = APIRouter(prefix="/delivery", tags=["Delivery Operations"])

class DeliveryStatusUpdateRequest(BaseModel):
    status: str

@router.get("/available", response_model=List[DeliveryOrderOut])
def list_available_orders(
    current_user = Depends(require_roles([UserRole.DELIVERY_PARTNER.value])),
    db: Session = Depends(get_db)
):
    orders = db.query(Order).filter(
        Order.status == OrderStatus.READY_FOR_DISPATCH.value,
        Order.delivery_partner_id == None
    ).order_by(Order.dispatched_at.desc()).all()

    return [format_delivery_order(o, db) for o in orders]

@router.get("/assigned", response_model=List[DeliveryOrderOut])
def list_assigned_orders(
    current_user = Depends(require_roles([UserRole.DELIVERY_PARTNER.value])),
    db: Session = Depends(get_db)
):
    courier = db.query(DeliveryPartnerProfile).filter(
        DeliveryPartnerProfile.user_id == current_user.id
    ).first()
    if not courier:
        return []

    orders = db.query(Order).filter(
        Order.delivery_partner_id == courier.id
    ).order_by(Order.created_at.desc()).all()

    return [format_delivery_order(o, db) for o in orders]

@router.post("/orders/{order_id}/accept", response_model=DeliveryOrderOut)
def accept_order(
    order_id: str,
    current_user = Depends(require_roles([UserRole.DELIVERY_PARTNER.value])),
    db: Session = Depends(get_db)
):
    order = delivery_accept_order(db=db, order_id=order_id, delivery_user=current_user)
    return format_delivery_order(order, db)

@router.post("/orders/{order_id}/delivery-evidence")
async def upload_delivery_evidence(
    order_id: str,
    photo: UploadFile = File(...),
    capture_source: str = Form(CaptureSource.CAMERA.value),
    current_user = Depends(require_roles([UserRole.DELIVERY_PARTNER.value])),
    db: Session = Depends(get_db)
):
    courier = db.query(DeliveryPartnerProfile).filter(
        DeliveryPartnerProfile.user_id == current_user.id
    ).first()
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order or order.delivery_partner_id != courier.id:
        raise HTTPException(status_code=403, detail="Order not assigned to this delivery partner.")

    file_bytes = await photo.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Empty image file.")

    source = resolve_capture_source(db, capture_source)

    evidence = record_order_evidence(
        db=db,
        order=order,
        user=current_user,
        evidence_type=EvidenceType.DELIVERY_COMPLETION,
        file_bytes=file_bytes,
        original_filename=photo.filename or "delivered.jpg",
        capture_source=source,
        device_metadata={"source": source.value.lower()}
    )

    return {
        "message": "Delivery completion photograph stored successfully.",
        "evidence_id": evidence.id,
        "url": storage_service.public_url(evidence.storage_path)
    }

@router.post("/orders/{order_id}/status")
def update_delivery_status(
    order_id: str,
    req: DeliveryStatusUpdateRequest,
    current_user = Depends(require_roles([UserRole.DELIVERY_PARTNER.value])),
    db: Session = Depends(get_db)
):
    order = delivery_update_order_status(
        db=db,
        order_id=order_id,
        new_status=req.status,
        delivery_user=current_user
    )
    return {"message": f"Order status updated to {order.status}", "status": order.status}

def format_delivery_order(o: Order, db: Session) -> dict:
    has_dispatch = db.query(OrderEvidence).filter(
        OrderEvidence.order_id == o.id,
        OrderEvidence.evidence_type == EvidenceType.RESTAURANT_DISPATCH.value
    ).first() is not None

    has_delivery = db.query(OrderEvidence).filter(
        OrderEvidence.order_id == o.id,
        OrderEvidence.evidence_type == EvidenceType.DELIVERY_COMPLETION.value
    ).first() is not None

    return {
        "id": o.id,
        "order_number": o.order_number,
        "status": o.status,
        "total_amount": o.total_amount,
        "restaurant_name": o.restaurant.name if o.restaurant else "Restaurant",
        "restaurant_address": o.restaurant.address if o.restaurant else "Restaurant Address",
        "delivery_address": o.delivery_address,
        "special_instructions": o.special_instructions,
        "placed_at": o.placed_at,
        "assigned_at": o.dispatched_at,  # or assignment timestamp
        "dispatched_at": o.dispatched_at,
        "delivered_at": o.delivered_at,
        "has_dispatch_evidence": has_dispatch,
        "has_delivery_evidence": has_delivery,
        "items": [
            {"item_name": it.item_name, "quantity": it.quantity} for it in o.items
        ]
    }
