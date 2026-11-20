import hashlib
import io
from typing import List, Optional
from decimal import Decimal

from PIL import Image
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.database.session import get_db
from backend.models.entities import (
    Restaurant, RestaurantStaff, Order, OrderItem, MenuItem, OrderEvidence, User
)
from backend.models.enums import UserRole, OrderStatus, EvidenceType, CaptureSource
from backend.schemas.restaurant import (
    MenuItemCreate, MenuItemUpdate, RestaurantOrderOut, MenuItemWithMappingsOut
)
from backend.services import menu_service
from backend.api.deps import require_roles
from backend.services.order_service import restaurant_update_order_status
from backend.services.evidence_service import record_order_evidence, resolve_capture_source
from backend.services import storage_service
from backend.core.config import settings

router = APIRouter(prefix="/restaurant", tags=["Restaurant Operations"])

class StatusUpdateRequest(BaseModel):
    status: str

@router.get("/me")
def get_my_restaurant(
    current_user = Depends(require_roles([UserRole.RESTAURANT.value])),
    db: Session = Depends(get_db)
):
    staff = db.query(RestaurantStaff).filter(RestaurantStaff.user_id == current_user.id).first()
    if not staff or not staff.restaurant:
        raise HTTPException(status_code=404, detail="Restaurant profile not found.")
    return {
        "id": staff.restaurant.id,
        "name": staff.restaurant.name,
        "cuisine_type": staff.restaurant.cuisine_type,
        "address": staff.restaurant.address,
        "rating": staff.restaurant.rating,
        "image_url": staff.restaurant.image_url
    }

@router.get("/orders", response_model=List[RestaurantOrderOut])
def list_restaurant_orders(
    current_user = Depends(require_roles([UserRole.RESTAURANT.value])),
    db: Session = Depends(get_db)
):
    staff = db.query(RestaurantStaff).filter(RestaurantStaff.user_id == current_user.id).first()
    if not staff:
        return []

    orders = db.query(Order).filter(
        Order.restaurant_id == staff.restaurant_id
    ).order_by(Order.created_at.desc()).all()

    results = []
    for o in orders:
        dispatch_ev = db.query(OrderEvidence).filter(
            OrderEvidence.order_id == o.id,
            OrderEvidence.evidence_type == EvidenceType.RESTAURANT_DISPATCH.value
        ).first()

        results.append({
            "id": o.id,
            "order_number": o.order_number,
            "status": o.status,
            "subtotal": o.subtotal,
            "total_amount": o.total_amount,
            "delivery_address": o.delivery_address,
            "special_instructions": o.special_instructions,
            "placed_at": o.placed_at,
            "customer_name": o.customer.user.full_name if o.customer and o.customer.user else "Customer",
            "customer_phone": o.customer.user.phone if o.customer and o.customer.user else None,
            "has_dispatch_evidence": dispatch_ev is not None,
            "dispatch_evidence_url": (
                storage_service.public_url(dispatch_ev.storage_path) if dispatch_ev else None
            ),
            "items": [
                {
                    "id": it.id,
                    "item_name": it.item_name,
                    "item_price": it.item_price,
                    "quantity": it.quantity,
                    "subtotal": it.subtotal
                } for it in o.items
            ]
        })
    return results

@router.post("/orders/{order_id}/dispatch-evidence")
async def upload_dispatch_evidence(
    order_id: str,
    photo: UploadFile = File(...),
    capture_source: str = Form(CaptureSource.CAMERA.value),
    current_user = Depends(require_roles([UserRole.RESTAURANT.value])),
    db: Session = Depends(get_db)
):
    staff = db.query(RestaurantStaff).filter(RestaurantStaff.user_id == current_user.id).first()
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order or order.restaurant_id != staff.restaurant_id:
        raise HTTPException(status_code=403, detail="Order not found or does not belong to this restaurant.")

    file_bytes = await photo.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Empty image file.")

    source = resolve_capture_source(db, capture_source)

    evidence = record_order_evidence(
        db=db,
        order=order,
        user=current_user,
        evidence_type=EvidenceType.RESTAURANT_DISPATCH,
        file_bytes=file_bytes,
        original_filename=photo.filename or "dispatch.jpg",
        capture_source=source,
        device_metadata={"source": source.value.lower()}
    )

    return {
        "message": "Dispatch photograph stored successfully.",
        "evidence_id": evidence.id,
        "url": storage_service.public_url(evidence.storage_path)
    }

@router.post("/orders/{order_id}/status")
def update_status(
    order_id: str,
    req: StatusUpdateRequest,
    current_user = Depends(require_roles([UserRole.RESTAURANT.value])),
    db: Session = Depends(get_db)
):
    order = restaurant_update_order_status(
        db=db,
        order_id=order_id,
        new_status=req.status,
        restaurant_user=current_user
    )
    return {"message": f"Order status updated to {order.status}", "status": order.status}

@router.get("/menu", response_model=List[MenuItemWithMappingsOut])
def get_restaurant_menu(
    current_user = Depends(require_roles([UserRole.RESTAURANT.value])),
    db: Session = Depends(get_db)
):
    staff = db.query(RestaurantStaff).filter(RestaurantStaff.user_id == current_user.id).first()
    if not staff:
        return []

    items = db.query(MenuItem).filter(
        MenuItem.restaurant_id == staff.restaurant_id,
        MenuItem.is_archived == False
    ).order_by(MenuItem.category, MenuItem.name).all()

    return [menu_service.serialise_menu_item(item) for item in items]

@router.post("/menu", response_model=MenuItemWithMappingsOut)
def add_menu_item(
    item_in: MenuItemCreate,
    current_user = Depends(require_roles([UserRole.RESTAURANT.value])),
    db: Session = Depends(get_db)
):
    staff = db.query(RestaurantStaff).filter(RestaurantStaff.user_id == current_user.id).first()
    if not staff:
        raise HTTPException(status_code=403, detail="Restaurant profile not found.")

    # Validate the mappings before creating anything, so a rejected ingredient
    # list does not leave a half-made dish behind.
    menu_service.validate_mappings(item_in.detection_mappings)

    item = MenuItem(
        restaurant_id=staff.restaurant_id,
        name=item_in.name,
        description=item_in.description,
        price=item_in.price,
        category=item_in.category,
        image_url=item_in.image_url or "/placeholder-food.jpg",
        is_available=item_in.is_available,
        is_archived=False
    )
    db.add(item)
    db.flush()

    menu_service.replace_detection_mappings(db, item, item_in.detection_mappings)

    db.commit()
    db.refresh(item)
    return menu_service.serialise_menu_item(item)

@router.put("/menu/{item_id}", response_model=MenuItemWithMappingsOut)
def edit_menu_item(
    item_id: str,
    item_in: MenuItemUpdate,
    current_user = Depends(require_roles([UserRole.RESTAURANT.value])),
    db: Session = Depends(get_db)
):
    staff = db.query(RestaurantStaff).filter(RestaurantStaff.user_id == current_user.id).first()
    item = db.query(MenuItem).filter(
        MenuItem.id == item_id, MenuItem.restaurant_id == staff.restaurant_id
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Menu item not found.")

    if item_in.name is not None:
        item.name = item_in.name
    if item_in.description is not None:
        item.description = item_in.description
    if item_in.price is not None:
        item.price = item_in.price
    if item_in.category is not None:
        item.category = item_in.category
    if item_in.image_url is not None:
        item.image_url = item_in.image_url
    if item_in.is_available is not None:
        item.is_available = item_in.is_available

    # None means "leave the ingredients alone"; a list replaces them wholesale.
    if item_in.detection_mappings is not None:
        menu_service.replace_detection_mappings(db, item, item_in.detection_mappings)

    db.commit()
    db.refresh(item)
    return menu_service.serialise_menu_item(item)

@router.delete("/menu/{item_id}")
def archive_menu_item(
    item_id: str,
    current_user = Depends(require_roles([UserRole.RESTAURANT.value])),
    db: Session = Depends(get_db)
):
    staff = db.query(RestaurantStaff).filter(RestaurantStaff.user_id == current_user.id).first()
    item = db.query(MenuItem).filter(
        MenuItem.id == item_id, MenuItem.restaurant_id == staff.restaurant_id
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Menu item not found.")

    item.is_archived = True
    item.is_available = False
    db.commit()
    return {"message": "Menu item archived successfully."}


# ---------------------------------------------------------------------------
# Dish photographs
#
# Menu images are public (storage_router serves /storage/menu/<file> without a
# token), so nothing sensitive may be written here and the bytes are decoded
# with PIL before being stored: a file that is not a real image is refused
# rather than served back to every visitor.
# ---------------------------------------------------------------------------

MENU_IMAGE_MAX_BYTES = 5 * 1024 * 1024
MENU_IMAGE_EXTENSIONS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}


@router.post("/menu/{item_id}/image", response_model=MenuItemWithMappingsOut)
async def upload_menu_item_image(
    item_id: str,
    photo: UploadFile = File(...),
    current_user = Depends(require_roles([UserRole.RESTAURANT.value])),
    db: Session = Depends(get_db),
):
    """Attach a photograph to a dish, replacing any previous upload."""
    staff = db.query(RestaurantStaff).filter(RestaurantStaff.user_id == current_user.id).first()
    item = db.query(MenuItem).filter(
        MenuItem.id == item_id,
        MenuItem.restaurant_id == (staff.restaurant_id if staff else None),
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Menu item not found.")

    file_bytes = await photo.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="The image file is empty.")
    if len(file_bytes) > MENU_IMAGE_MAX_BYTES:
        raise HTTPException(
            status_code=413,
            detail="That image is larger than 5 MB. Please use a smaller photo.",
        )

    try:
        with Image.open(io.BytesIO(file_bytes)) as probe:
            probe.verify()
            image_format = (probe.format or "").upper()
    except Exception:
        raise HTTPException(
            status_code=400,
            detail="That file could not be read as an image. Use a JPEG, PNG or WEBP.",
        )

    if image_format not in MENU_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"{image_format or 'That format'} is not supported. Use a JPEG, PNG or WEBP.",
        )

    extension = MENU_IMAGE_EXTENSIONS[image_format]
    digest = hashlib.sha256(file_bytes).hexdigest()[:10]
    filename = f"dish_{item.id}_{digest}{extension}"

    target_dir = settings.MENU_IMAGES_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / filename).write_bytes(file_bytes)

    # Drop the dish's previous upload so replacing a photo does not leave the
    # old one on disk. Only this dish's own uploads are ever removed.
    previous = (item.image_url or "").rsplit("/", 1)[-1]
    if (
        previous.startswith(f"dish_{item.id}_")
        and previous != filename
    ):
        (target_dir / previous).unlink(missing_ok=True)

    item.image_url = f"{settings.API_V1_STR}/storage/menu/{filename}"
    db.commit()
    db.refresh(item)
    return menu_service.serialise_menu_item(item)
