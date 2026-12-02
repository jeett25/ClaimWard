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
    # Who the admin holds responsible. Optional, and left unset it records NULL
    # rather than a guess -- the ledger distinguishes "not recorded" from the
    # explicit "NONE". The admin review screen in Phase 2a is where this should
    # become a required field on an approval, since by then the reviewer is
    # looking at the whole evidence chain and is the best-placed judge of it.
    fault_party: Optional[str] = Field(
        default=None, pattern="^(RESTAURANT|DELIVERY_PARTNER|CUSTOMER|NONE)$"
    )

class RefundTransactionOut(BaseModel):
    id: str
    order_id: str
    order_number: str
    complaint_id: str
    complaint_number: str
    amount: Decimal
    status: str
    reason: str
    # None for rows recorded before fault was tracked, which is different from
    # the string "NONE" meaning the evidence attributed nobody.
    fault_party: Optional[str] = None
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


class TrustEventOut(BaseModel):
    id: str
    event_type: str
    delta: float
    score_before: float
    score_after: float
    reason: str
    complaint_id: Optional[str] = None
    order_id: Optional[str] = None
    created_at: datetime


class TrustSummaryOut(BaseModel):
    subject_type: str
    subject_id: str
    name: str
    score: float
    band: str
    event_count: int
    orders: int
    confirmed_faults: int
    # Faults per 100 orders. Volume-independent, so a 500-order kitchen and a
    # 50-order kitchen can actually be compared.
    fault_rate_per_100: float
    recent_events: List[TrustEventOut] = []


class TrustAdjustRequest(BaseModel):
    subject_type: str = Field(pattern="^(CUSTOMER|DELIVERY_PARTNER|RESTAURANT)$")
    subject_id: str
    new_score: Decimal = Field(ge=Decimal("0"), le=Decimal("100"))
    reason: str = Field(min_length=5, max_length=500)


class SettingUpdateRequest(BaseModel):
    key: str = Field(min_length=1, max_length=100)
    value: Any
