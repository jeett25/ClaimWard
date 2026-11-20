from pydantic import BaseModel, Field
from typing import Literal, Optional, List
from decimal import Decimal
from datetime import datetime

class DetectionMappingIn(BaseModel):
    """One detectable ingredient of a dish.

    The class name must be one the ingredient model knows (see
    /api/system/detector-classes); anything else is rejected, because a mapping
    the detector cannot see makes the dish unverifiable.
    """
    expected_ingredient_or_class: str = Field(min_length=1, max_length=100)
    min_expected_count: int = Field(default=1, ge=1, le=50)
    # COUNTED compares numbers and supports a proportional refund on a
    # shortfall. PRESENCE only asks whether the ingredient is visible, for
    # garnishes and sauces where no sensible count exists.
    measurement: Literal["COUNTED", "PRESENCE"] = "COUNTED"
    # Exactly one mapping per dish is the primary: the class standing for the
    # whole item rather than a component. It decides whether a complaint is a
    # MAJOR claim (a whole dish missing, refundable) or MINOR (an ingredient).
    is_primary: bool = False
    # Whether the customer may ask for this to be left out at order time.
    is_removable: bool = False


class DetectionMappingOut(BaseModel):
    id: str
    expected_ingredient_or_class: str
    min_expected_count: int
    measurement: str
    is_primary: bool
    is_removable: bool

    class Config:
        from_attributes = True


class MenuItemCreate(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    description: Optional[str] = None
    price: Decimal = Field(gt=0)
    category: str
    image_url: Optional[str] = None
    is_available: bool = True
    detection_mappings: List[DetectionMappingIn] = Field(default_factory=list)


class MenuItemUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    price: Optional[Decimal] = None
    category: Optional[str] = None
    image_url: Optional[str] = None
    is_available: Optional[bool] = None
    # Omit to leave mappings untouched; send a list to replace them wholesale.
    detection_mappings: Optional[List[DetectionMappingIn]] = None


class MenuItemWithMappingsOut(BaseModel):
    id: str
    restaurant_id: str
    name: str
    description: Optional[str] = None
    price: Decimal
    category: str
    image_url: Optional[str] = None
    is_available: bool
    detection_mappings: List[DetectionMappingOut] = []
    # True when the dish has no mappings at all: complaints about it cannot be
    # checked against the photo and fall straight to the unverifiable path.
    is_detection_unsupported: bool = False

    class Config:
        from_attributes = True


class DetectorClassOut(BaseModel):
    index: int
    name: str

class RestaurantOrderItemOut(BaseModel):
    id: str
    item_name: str
    item_price: Decimal
    quantity: int
    subtotal: Decimal

class RestaurantOrderOut(BaseModel):
    id: str
    order_number: str
    status: str
    subtotal: Decimal
    total_amount: Decimal
    delivery_address: str
    special_instructions: Optional[str] = None
    placed_at: datetime
    customer_name: str
    customer_phone: Optional[str] = None
    has_dispatch_evidence: bool = False
    dispatch_evidence_url: Optional[str] = None
    items: List[RestaurantOrderItemOut]

    class Config:
        from_attributes = True
