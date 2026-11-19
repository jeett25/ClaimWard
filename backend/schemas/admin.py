from pydantic import BaseModel, Field
from typing import Optional, List, Any
from decimal import Decimal
from datetime import datetime

class AdminMetricsOut(BaseModel):
    total_orders: int
    active_orders: int
    delivered_orders: int
    total_complaints: int
    pending_ai_review: int
    approved_complaints: int
    rejected_complaints: int
    escalated_complaints: int
    total_refund_amount: Decimal

class ComplaintOverrideRequest(BaseModel):
    decision: str = Field(pattern="^(APPROVED|REJECTED|ESCALATED|MANUAL_REVIEW)$")
    override_reason: str = Field(min_length=5)
    refund_amount: Decimal = Field(ge=Decimal("0.00"))

class RefundTransactionOut(BaseModel):
    id: str
    order_id: str
    order_number: str
    complaint_id: str
    complaint_number: str
    amount: Decimal
    status: str
    reason: str
    processed_by: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True

class AdminAuditLogOut(BaseModel):
    id: str
    user_id: str
    user_name: str
    action: str
    target_type: str
    target_id: str
    details: Optional[Any] = None
    created_at: datetime

    class Config:
        from_attributes = True
