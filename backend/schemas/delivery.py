from pydantic import BaseModel
from typing import Optional, List
from decimal import Decimal
from datetime import datetime

class DeliveryOrderItemOut(BaseModel):
    item_name: str
    quantity: int

class DeliveryOrderOut(BaseModel):
    id: str
    order_number: str
    status: str
    total_amount: Decimal
    restaurant_name: str
    restaurant_address: str
    delivery_address: str
    special_instructions: Optional[str] = None
    placed_at: datetime
    assigned_at: Optional[datetime] = None
    dispatched_at: Optional[datetime] = None
    delivered_at: Optional[datetime] = None
    has_dispatch_evidence: bool = False
    has_delivery_evidence: bool = False
    items: List[DeliveryOrderItemOut]

    class Config:
        from_attributes = True
