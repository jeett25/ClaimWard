from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from backend.database.session import get_db
from backend.core.config import settings
from backend.models.entities import OrderEvidence, ComplaintEvidence, CustomerProfile, RestaurantStaff, DeliveryPartnerProfile, User
from backend.models.enums import UserRole
from backend.api.deps import get_current_user

router = APIRouter(prefix="/storage", tags=["Storage & Evidence Retrieval"])

@router.get("/menu/{filename}")
def get_menu_image(filename: str):
    safe_filename = Path(filename).name  # Prevent path traversal
    file_path = settings.MENU_IMAGES_DIR / safe_filename
    if not file_path.exists():
        # Fallback to mega project display data if present
        fallback_path = settings.STORAGE_DIR.parent / "data" / "mega-project-display-data" / safe_filename
        if fallback_path.exists():
            return FileResponse(fallback_path)
        raise HTTPException(status_code=404, detail="Menu image not found.")
    return FileResponse(file_path)

@router.get("/evidence/{filename}")
def get_evidence_image(
    filename: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    safe_filename = Path(filename).name  # Prevent path traversal
    file_path = settings.EVIDENCE_DIR / safe_filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Evidence file not found.")

    # Authorization Check
    if current_user.role == UserRole.ADMIN.value:
        return FileResponse(file_path)

    # Check if this evidence belongs to an order
    order_ev = db.query(OrderEvidence).filter(OrderEvidence.file_name == safe_filename).first()
    if order_ev:
        order = order_ev.order
        if current_user.role == UserRole.CUSTOMER.value:
            cust_prof = db.query(CustomerProfile).filter(CustomerProfile.user_id == current_user.id).first()
            if not cust_prof or order.customer_id != cust_prof.id:
                raise HTTPException(status_code=403, detail="Unauthorized access to order evidence.")
        elif current_user.role == UserRole.RESTAURANT.value:
            staff = db.query(RestaurantStaff).filter(RestaurantStaff.user_id == current_user.id).first()
            if not staff or order.restaurant_id != staff.restaurant_id:
                raise HTTPException(status_code=403, detail="Unauthorized access to order evidence.")
        elif current_user.role == UserRole.DELIVERY_PARTNER.value:
            deliv = db.query(DeliveryPartnerProfile).filter(DeliveryPartnerProfile.user_id == current_user.id).first()
            if not deliv or order.delivery_partner_id != deliv.id:
                raise HTTPException(status_code=403, detail="Unauthorized access to order evidence.")
        return FileResponse(file_path)

    # Check if this is complaint evidence
    comp_ev = db.query(ComplaintEvidence).filter(ComplaintEvidence.file_name == safe_filename).first()
    if comp_ev:
        complaint = comp_ev.complaint
        order = complaint.order
        if current_user.role == UserRole.CUSTOMER.value:
            cust_prof = db.query(CustomerProfile).filter(CustomerProfile.user_id == current_user.id).first()
            if not cust_prof or complaint.customer_id != cust_prof.id:
                raise HTTPException(status_code=403, detail="Unauthorized access to complaint evidence.")
        elif current_user.role == UserRole.RESTAURANT.value:
            staff = db.query(RestaurantStaff).filter(RestaurantStaff.user_id == current_user.id).first()
            if not staff or order.restaurant_id != staff.restaurant_id:
                raise HTTPException(status_code=403, detail="Unauthorized access to complaint evidence.")
        else:
            raise HTTPException(status_code=403, detail="Unauthorized access to complaint evidence.")
        return FileResponse(file_path)

    raise HTTPException(status_code=404, detail="Evidence record not found.")
