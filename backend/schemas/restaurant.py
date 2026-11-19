from pydantic import BaseModel, Field
from typing import Optional, List
from decimal import Decimal
from datetime import datetime

class MenuItemCreate(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    description: Optional[str] = None
    price: Decimal = Field(gt=0)
    category: str
    image_url: Optional[str] = None
    is_available: bool = True

class MenuItemUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    price: Optional[Decimal] = None
    category: Optional[str] = None
    image_url: Optional[str] = None
    is_available: Optional[bool] = None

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
