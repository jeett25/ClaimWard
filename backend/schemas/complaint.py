from pydantic import BaseModel
from typing import Optional, List, Any
from decimal import Decimal
from datetime import datetime

class ComplaintCreate(BaseModel):
    order_id: str
    category: str
    affected_order_item_id: Optional[str] = None
    description: str

class ComplaintEvidenceOut(BaseModel):
    id: str
    file_name: str
    file_size: int
    mime_type: str
    created_at: datetime
    url: str

class ModelInferenceOut(BaseModel):
    id: str
    model_name: str
    status: str
    duration_ms: Decimal
    summary_verdict: str
    confidence: Decimal
    similarity_score: Optional[Decimal] = None
    raw_detections: Optional[Any] = None
    created_at: datetime

class ComplaintDecisionOut(BaseModel):
    id: str
    decision: str
    recommended_refund_amount: Decimal
    confidence_score: Decimal
    explanation: str
    is_automated: bool
    override_reason: Optional[str] = None
    decided_at: datetime

class ComplaintOut(BaseModel):
    id: str
    complaint_number: str
    order_id: str
    order_number: str
    customer_id: str
    category: str
    affected_order_item_id: Optional[str] = None
    affected_item_name: Optional[str] = None
    description: str
    status: str
    created_at: datetime
    evidence_items: List[ComplaintEvidenceOut] = []
    inference_results: List[ModelInferenceOut] = []
    decisions: List[ComplaintDecisionOut] = []
    latest_decision: Optional[ComplaintDecisionOut] = None
    refund_amount: Decimal = Decimal("0.00")

    class Config:
        from_attributes = True
