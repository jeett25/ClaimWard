from pydantic import BaseModel, Field
from typing import Optional, List
from decimal import Decimal
from datetime import datetime

class RemovableIngredientOut(BaseModel):
    """An ingredient the customer may ask to have left out of this dish."""
    name: str


class MenuIngredientOut(BaseModel):
    """One ingredient of a dish, as the customer sees it.

    The customer used to be shown only the *removable* ingredients, so a dish
    whose recipe the restaurant had just edited looked unchanged on the
    ordering page -- adding a patty to a burger was invisible, and a customer
    could not tell which parts of a dish the system is able to check.
    """
    name: str
    measurement: str
    expected_count: int
    is_primary: bool
    is_removable: bool


class MenuItemOut(BaseModel):
    id: str
    restaurant_id: str
    name: str
    description: Optional[str] = None
    price: Decimal
    category: str
    image_url: Optional[str] = None
    is_available: bool
    removable_ingredients: List[RemovableIngredientOut] = []
    ingredients: List[MenuIngredientOut] = []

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
    # Detector class names the customer asked to leave out ("no tomato").
    # Validated against the dish's removable ingredients when the order is
    # placed, and stored structurally rather than as free text, so a later
    # complaint about an unwanted ingredient can actually be checked.
    excluded_ingredients: List[str] = Field(default_factory=list, max_length=20)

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
    excluded_ingredients: List[str] = []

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
    # Why not, in words the UI can show instead of a dead button.
    complaint_block_reason: Optional[str] = None
    refundable_remaining: Decimal = Decimal("0.00")
    # A complaint on this order that was rejected once and still has its second
    # photo attempt available, with the live conversation to return to. Both are
    # None unless there is genuinely something to resume -- the customer was
    # promised another attempt, so they need a way back to it. See
    # `_complaint_state`.
    resume_conversation_id: Optional[str] = None
    resume_complaint_number: Optional[str] = None

    class Config:
        from_attributes = True
