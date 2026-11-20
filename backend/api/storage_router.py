"""Authorised retrieval of stored files.

Menu images are public. Evidence photographs are not: every request is checked
against the requester's relationship to the order the photo belongs to, so a
customer can only see their own order's evidence, a restaurant only its own
orders', and a courier only deliveries assigned to them.

Evidence paths are nested per order ("evidence/ORD-.../01_dispatch_....jpg"),
so the route takes a path rather than a bare filename. Traversal is handled in
storage_service, which refuses to resolve anything outside the storage root.
"""
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from backend.api.deps import get_current_user
from backend.core.config import settings
from backend.database.session import get_db
from backend.models.entities import (
    ComplaintEvidence, CustomerProfile, DeliveryPartnerProfile,
    OrderEvidence, RestaurantStaff, User,
)
from backend.models.enums import UserRole
from backend.services import annotation_service, storage_service

router = APIRouter(prefix="/storage", tags=["Storage & Evidence Retrieval"])


@router.get("/menu/{filename}")
def get_menu_image(filename: str):
    safe_filename = Path(filename).name  # prevent traversal
    file_path = settings.MENU_IMAGES_DIR / safe_filename
    if file_path.exists():
        return FileResponse(file_path)

    # Seeded menus point at the sample image set.
    fallback_path = (
        settings.STORAGE_DIR.parent / "data" / "mega-project-display-data" / safe_filename
    )
    if fallback_path.exists():
        return FileResponse(fallback_path)

    raise HTTPException(status_code=404, detail="Menu image not found.")


def _authorise_order_evidence(evidence: OrderEvidence, user: User, db: Session) -> None:
    order = evidence.order
    if order is None:
        raise HTTPException(status_code=404, detail="Evidence record not found.")

    if user.role == UserRole.CUSTOMER.value:
        profile = db.query(CustomerProfile).filter(
            CustomerProfile.user_id == user.id
        ).first()
        if not profile or order.customer_id != profile.id:
            raise HTTPException(status_code=403, detail="Unauthorized access to order evidence.")

    elif user.role == UserRole.RESTAURANT.value:
        staff = db.query(RestaurantStaff).filter(
            RestaurantStaff.user_id == user.id
        ).first()
        if not staff or order.restaurant_id != staff.restaurant_id:
            raise HTTPException(status_code=403, detail="Unauthorized access to order evidence.")

    elif user.role == UserRole.DELIVERY_PARTNER.value:
        courier = db.query(DeliveryPartnerProfile).filter(
            DeliveryPartnerProfile.user_id == user.id
        ).first()
        if not courier or order.delivery_partner_id != courier.id:
            raise HTTPException(status_code=403, detail="Unauthorized access to order evidence.")


def _authorise_complaint_evidence(evidence: ComplaintEvidence, user: User, db: Session) -> None:
    complaint = evidence.complaint
    if complaint is None or complaint.order is None:
        raise HTTPException(status_code=404, detail="Evidence record not found.")

    if user.role == UserRole.CUSTOMER.value:
        profile = db.query(CustomerProfile).filter(
            CustomerProfile.user_id == user.id
        ).first()
        if not profile or complaint.customer_id != profile.id:
            raise HTTPException(status_code=403, detail="Unauthorized access to complaint evidence.")

    elif user.role == UserRole.RESTAURANT.value:
        staff = db.query(RestaurantStaff).filter(
            RestaurantStaff.user_id == user.id
        ).first()
        if not staff or complaint.order.restaurant_id != staff.restaurant_id:
            raise HTTPException(status_code=403, detail="Unauthorized access to complaint evidence.")

    else:
        # Delivery partners do not see complaint photographs.
        raise HTTPException(status_code=403, detail="Unauthorized access to complaint evidence.")


@router.get("/evidence/{file_path:path}")
def get_evidence_image(
    file_path: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    relative_path = f"evidence/{file_path}"

    try:
        resolved = storage_service.resolve(relative_path)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid evidence path.")

    if not resolved.exists():
        raise HTTPException(status_code=404, detail="Evidence file not found.")

    # Admins see everything.
    if current_user.role == UserRole.ADMIN.value:
        return FileResponse(resolved)

    # An annotated image is a derived file with no row of its own, so it is
    # authorised against the photograph it was drawn from. Without this it can
    # only ever 404, because the lookup below finds nothing.
    lookup_path = annotation_service.source_path_for(relative_path) or relative_path

    order_ev = db.query(OrderEvidence).filter(
        OrderEvidence.storage_path == lookup_path
    ).first()
    if order_ev:
        _authorise_order_evidence(order_ev, current_user, db)
        return FileResponse(resolved)

    complaint_ev = db.query(ComplaintEvidence).filter(
        ComplaintEvidence.storage_path == lookup_path
    ).first()
    if complaint_ev:
        _authorise_complaint_evidence(complaint_ev, current_user, db)
        return FileResponse(resolved)

    # A file on disk with no record behind it is not servable: without a record
    # there is nothing to authorise against.
    raise HTTPException(status_code=404, detail="Evidence record not found.")
