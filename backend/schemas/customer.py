from pydantic import BaseModel, Field
from typing import Optional, List
from decimal import Decimal
from datetime import datetime

class MenuItemOut(BaseModel):
    id: str
    restaurant_id: str
    name: str
    description: Optional[str] = None
    price: Decimal
    category: str
    image_url: Optional[str] = None
    is_available: bool

    class Config:
        from_attributes = True

class RestaurantOut(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    cuisine_type: str
    address: str
    rating: Decimal
    image_url: Optional[str] = None
    menu_items: Optional[List[MenuItemOut]] = None

    class Config:
        from_attributes = True

class CartItemIn(BaseModel):
    menu_item_id: str
    quantity: int = Field(gt=0, le=50)

class OrderCreate(BaseModel):
    restaurant_id: str
    items: List[CartItemIn]
    delivery_address: str
    special_instructions: Optional[str] = None

class OrderItemOut(BaseModel):
    id: str
    menu_item_id: str
    item_name: str
    item_price: Decimal
    quantity: int
    subtotal: Decimal

    class Config:
        from_attributes = True

class OrderOut(BaseModel):
    id: str
    order_number: str
    restaurant_id: str
    restaurant_name: str
    status: str
    subtotal: Decimal
    delivery_fee: Decimal
    total_amount: Decimal
    refundable_amount: Decimal
    refunded_amount: Decimal
    delivery_address: str
    special_instructions: Optional[str] = None
    placed_at: datetime
    dispatched_at: Optional[datetime] = None
    delivered_at: Optional[datetime] = None
    items: List[OrderItemOut]
    can_complain: bool = False

    class Config:
        from_attributes = True
