import uuid
from datetime import datetime
from sqlalchemy import (
    Column, String, Integer, Numeric, Boolean, DateTime, ForeignKey,
    Text, JSON, UniqueConstraint, Index
)
from sqlalchemy.orm import relationship
from backend.database.session import Base
from backend.models.enums import (
    UserRole, OrderStatus, EvidenceType, ComplaintCategory,
    ComplaintStatus, DecisionStatus, RefundStatus, AssignmentStatus
)

def generate_uuid() -> str:
    return str(uuid.uuid4())

# 1. Users
class User(Base):
    __tablename__ = "users"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(50), nullable=False, index=True)
    full_name = Column(String(255), nullable=False)
    phone = Column(String(50), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    customer_profile = relationship("CustomerProfile", back_populates="user", uselist=False)
    restaurant_staff = relationship("RestaurantStaff", back_populates="user", uselist=False)
    delivery_profile = relationship("DeliveryPartnerProfile", back_populates="user", uselist=False)

# 2. CustomerProfiles
class CustomerProfile(Base):
    __tablename__ = "customer_profiles"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    user = relationship("User", back_populates="customer_profile")
    addresses = relationship("CustomerAddress", back_populates="customer")
    orders = relationship("Order", back_populates="customer")
    complaints = relationship("Complaint", back_populates="customer")

# 3. Restaurants
class Restaurant(Base):
    __tablename__ = "restaurants"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    name = Column(String(255), nullable=False, index=True)
    description = Column(Text, nullable=True)
    cuisine_type = Column(String(100), nullable=False, default="North Indian")
    address = Column(String(500), nullable=False)
    rating = Column(Numeric(2, 1), default=4.5)
    image_url = Column(String(500), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    staff = relationship("RestaurantStaff", back_populates="restaurant")
    menu_items = relationship("MenuItem", back_populates="restaurant")
    orders = relationship("Order", back_populates="restaurant")

# 4. RestaurantStaff
class RestaurantStaff(Base):
    __tablename__ = "restaurant_staff"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    restaurant_id = Column(String(36), ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    user = relationship("User", back_populates="restaurant_staff")
    restaurant = relationship("Restaurant", back_populates="staff")

# 5. DeliveryPartnerProfiles
class DeliveryPartnerProfile(Base):
    __tablename__ = "delivery_partner_profiles"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    vehicle_type = Column(String(50), default="Motorcycle", nullable=False)
    is_available = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    user = relationship("User", back_populates="delivery_profile")
    assignments = relationship("DeliveryAssignment", back_populates="delivery_partner")
    assigned_orders = relationship("Order", back_populates="delivery_partner")

# 6. MenuItems
class MenuItem(Base):
    __tablename__ = "menu_items"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    restaurant_id = Column(String(36), ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    price = Column(Numeric(10, 2), nullable=False)
    category = Column(String(100), nullable=False)
    image_url = Column(String(500), nullable=True)
    is_available = Column(Boolean, default=True, nullable=False)
    is_archived = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    restaurant = relationship("Restaurant", back_populates="menu_items")
    detection_mappings = relationship("MenuItemDetectionMapping", back_populates="menu_item")

# 7. MenuItemDetectionMappings
class MenuItemDetectionMapping(Base):
    __tablename__ = "menu_item_detection_mappings"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    menu_item_id = Column(String(36), ForeignKey("menu_items.id", ondelete="CASCADE"), nullable=False, index=True)
    expected_ingredient_or_class = Column(String(100), nullable=False)
    detector_model = Column(String(50), default="ingredients_detect", nullable=False)
    min_expected_count = Column(Integer, default=1, nullable=False)
    notes = Column(String(255), nullable=True)

    menu_item = relationship("MenuItem", back_populates="detection_mappings")

# 8. CustomerAddresses
class CustomerAddress(Base):
    __tablename__ = "customer_addresses"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    customer_id = Column(String(36), ForeignKey("customer_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    address_line = Column(String(500), nullable=False)
    city = Column(String(100), default="Mumbai", nullable=False)
    postal_code = Column(String(20), default="400001", nullable=False)
    landmark = Column(String(255), nullable=True)
    is_default = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    customer = relationship("CustomerProfile", back_populates="addresses")

# 9. Orders
class Order(Base):
    __tablename__ = "orders"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    order_number = Column(String(50), unique=True, nullable=False, index=True)
    customer_id = Column(String(36), ForeignKey("customer_profiles.id"), nullable=False, index=True)
    restaurant_id = Column(String(36), ForeignKey("restaurants.id"), nullable=False, index=True)
    delivery_partner_id = Column(String(36), ForeignKey("delivery_partner_profiles.id"), nullable=True, index=True)
    status = Column(String(50), default=OrderStatus.PLACED.value, nullable=False, index=True)
    subtotal = Column(Numeric(10, 2), nullable=False)
    delivery_fee = Column(Numeric(10, 2), default=0.0, nullable=False)
    total_amount = Column(Numeric(10, 2), nullable=False)
    refundable_amount = Column(Numeric(10, 2), nullable=False)
    refunded_amount = Column(Numeric(10, 2), default=0.0, nullable=False)
    delivery_address = Column(String(500), nullable=False)
    special_instructions = Column(Text, nullable=True)
    placed_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    dispatched_at = Column(DateTime, nullable=True)
    delivered_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    customer = relationship("CustomerProfile", back_populates="orders")
    restaurant = relationship("Restaurant", back_populates="orders")
    delivery_partner = relationship("DeliveryPartnerProfile", back_populates="assigned_orders")
    items = relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")
    status_history = relationship("OrderStatusHistory", back_populates="order", cascade="all, delete-orphan")
    evidence_items = relationship("OrderEvidence", back_populates="order", cascade="all, delete-orphan")
    delivery_assignments = relationship("DeliveryAssignment", back_populates="order", cascade="all, delete-orphan")
    complaints = relationship("Complaint", back_populates="order")
    refund_transactions = relationship("RefundTransaction", back_populates="order")

# 10. OrderItems
class OrderItem(Base):
    __tablename__ = "order_items"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    order_id = Column(String(36), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    menu_item_id = Column(String(36), ForeignKey("menu_items.id"), nullable=False)
    item_name = Column(String(255), nullable=False)
    item_price = Column(Numeric(10, 2), nullable=False)
    quantity = Column(Integer, nullable=False)
    subtotal = Column(Numeric(10, 2), nullable=False)

    order = relationship("Order", back_populates="items")
    menu_item = relationship("MenuItem")

# 11. OrderStatusHistory
class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    order_id = Column(String(36), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    from_status = Column(String(50), nullable=True)
    to_status = Column(String(50), nullable=False)
    changed_by_user_id = Column(String(36), ForeignKey("users.id"), nullable=False)
    reason = Column(String(500), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    order = relationship("Order", back_populates="status_history")
    changed_by_user = relationship("User")

# 12. DeliveryAssignments
class DeliveryAssignment(Base):
    __tablename__ = "delivery_assignments"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    order_id = Column(String(36), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    delivery_partner_id = Column(String(36), ForeignKey("delivery_partner_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    status = Column(String(50), default=AssignmentStatus.OFFERED.value, nullable=False)
    assigned_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    completed_at = Column(DateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint("order_id", "delivery_partner_id", name="uq_order_delivery_assignment"),
    )

    order = relationship("Order", back_populates="delivery_assignments")
    delivery_partner = relationship("DeliveryPartnerProfile", back_populates="assignments")

# 13. OrderEvidence
class OrderEvidence(Base):
    __tablename__ = "order_evidence"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    order_id = Column(String(36), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_id = Column(String(36), ForeignKey("users.id"), nullable=False)
    actor_role = Column(String(50), nullable=False)
    evidence_type = Column(String(50), nullable=False)
    storage_path = Column(String(500), nullable=False)
    file_name = Column(String(255), nullable=False)
    mime_type = Column(String(100), nullable=False)
    file_size = Column(Integer, nullable=False)
    sha256_hash = Column(String(64), nullable=False)
    device_metadata = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    order = relationship("Order", back_populates="evidence_items")
    actor = relationship("User")

# 14. Complaints
class Complaint(Base):
    __tablename__ = "complaints"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    complaint_number = Column(String(50), unique=True, nullable=False, index=True)
    order_id = Column(String(36), ForeignKey("orders.id"), nullable=False, index=True)
    customer_id = Column(String(36), ForeignKey("customer_profiles.id"), nullable=False, index=True)
    category = Column(String(50), nullable=False, index=True)
    affected_order_item_id = Column(String(36), ForeignKey("order_items.id"), nullable=True)
    description = Column(Text, nullable=False)
    status = Column(String(50), default=ComplaintStatus.PENDING.value, nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    order = relationship("Order", back_populates="complaints")
    customer = relationship("CustomerProfile", back_populates="complaints")
    affected_order_item = relationship("OrderItem")
    evidence_items = relationship("ComplaintEvidence", back_populates="complaint", cascade="all, delete-orphan")
    inference_results = relationship("ModelInferenceResult", back_populates="complaint", cascade="all, delete-orphan")
    decisions = relationship("ComplaintDecision", back_populates="complaint", cascade="all, delete-orphan")
    refund_transactions = relationship("RefundTransaction", back_populates="complaint")

# 15. ComplaintEvidence
class ComplaintEvidence(Base):
    __tablename__ = "complaint_evidence"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    complaint_id = Column(String(36), ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False, index=True)
    storage_path = Column(String(500), nullable=False)
    file_name = Column(String(255), nullable=False)
    mime_type = Column(String(100), nullable=False)
    file_size = Column(Integer, nullable=False)
    sha256_hash = Column(String(64), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    complaint = relationship("Complaint", back_populates="evidence_items")

# 16. ModelInferenceResults
class ModelInferenceResult(Base):
    __tablename__ = "model_inference_results"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    complaint_id = Column(String(36), ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False, index=True)
    model_name = Column(String(100), nullable=False)
    model_version = Column(String(50), nullable=False)
    status = Column(String(50), nullable=False)  # SUCCESS, FAILED
    duration_ms = Column(Numeric(10, 2), nullable=False)
    raw_detections = Column(JSON, nullable=True)
    summary_verdict = Column(String(100), nullable=False)
    confidence = Column(Numeric(5, 4), nullable=False)
    similarity_score = Column(Numeric(5, 4), nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    complaint = relationship("Complaint", back_populates="inference_results")

# 17. ComplaintDecisions
class ComplaintDecision(Base):
    __tablename__ = "complaint_decisions"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    complaint_id = Column(String(36), ForeignKey("complaints.id", ondelete="CASCADE"), nullable=False, index=True)
    decision = Column(String(50), nullable=False)
    recommended_refund_amount = Column(Numeric(10, 2), default=0.0, nullable=False)
    confidence_score = Column(Numeric(5, 4), default=0.0, nullable=False)
    explanation = Column(Text, nullable=False)
    is_automated = Column(Boolean, default=True, nullable=False)
    decided_by_user_id = Column(String(36), ForeignKey("users.id"), nullable=True)
    previous_decision = Column(String(50), nullable=True)
    override_reason = Column(Text, nullable=True)
    decided_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    complaint = relationship("Complaint", back_populates="decisions")
    decided_by_user = relationship("User")

# 18. RefundTransactions
class RefundTransaction(Base):
    __tablename__ = "refund_transactions"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    order_id = Column(String(36), ForeignKey("orders.id"), nullable=False, index=True)
    complaint_id = Column(String(36), ForeignKey("complaints.id"), nullable=False, index=True)
    amount = Column(Numeric(10, 2), nullable=False)
    status = Column(String(50), default=RefundStatus.RECORDED.value, nullable=False)
    reason = Column(String(500), nullable=False)
    processed_by_user_id = Column(String(36), ForeignKey("users.id"), nullable=True)
    idempotency_key = Column(String(100), unique=True, nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    order = relationship("Order", back_populates="refund_transactions")
    complaint = relationship("Complaint", back_populates="refund_transactions")
    processed_by_user = relationship("User")

# 19. AdminAuditLogs
class AdminAuditLog(Base):
    __tablename__ = "admin_audit_logs"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    user_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    action = Column(String(100), nullable=False, index=True)
    target_type = Column(String(100), nullable=False)
    target_id = Column(String(100), nullable=False)
    details = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    user = relationship("User")

# 20. ApplicationSettings
class ApplicationSetting(Base):
    __tablename__ = "application_settings"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    setting_key = Column(String(100), unique=True, nullable=False, index=True)
    setting_value = Column(JSON, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
