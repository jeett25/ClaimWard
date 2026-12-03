import uuid
from datetime import datetime
from decimal import Decimal
from sqlalchemy import (
    Column, String, Integer, Numeric, Boolean, DateTime, ForeignKey,
    Text, JSON, UniqueConstraint, Index, false
)
from sqlalchemy.orm import relationship
from backend.database.session import Base
from backend.models.enums import (
    AppealStatus, UserRole, OrderStatus, EvidenceType, ComplaintCategory,
    ComplaintStatus, DecisionStatus, RefundStatus, AssignmentStatus,
    CaptureSource, ConversationStatus, ConversationStep, MessageRole,
    FraudSubjectType, IngredientMeasurement
)

# Trust/fraud scores start here and are clamped to [0, 100].
# Deltas are applied only by fraud_score_service from fixed rules.
INITIAL_TRUST_SCORE = Decimal("100.00")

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
    fraud_score = Column(
        Numeric(5, 2), default=INITIAL_TRUST_SCORE,
        server_default=str(INITIAL_TRUST_SCORE), nullable=False
    )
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
    fraud_score = Column(
        Numeric(5, 2), default=INITIAL_TRUST_SCORE,
        server_default=str(INITIAL_TRUST_SCORE), nullable=False
    )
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
    fraud_score = Column(
        Numeric(5, 2), default=INITIAL_TRUST_SCORE,
        server_default=str(INITIAL_TRUST_SCORE), nullable=False
    )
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
    # Per serving of the dish. Multiplied by the ordered quantity to build the
    # expected multiset. Ignored when measurement is PRESENCE.
    min_expected_count = Column(Integer, default=1, nullable=False)
    # COUNTED or PRESENCE -- see enums.IngredientMeasurement. Counting a
    # garnish is noise, so uncountable ingredients are checked for presence.
    measurement = Column(
        String(20), default=IngredientMeasurement.COUNTED.value, nullable=False
    )
    # Marks the class that represents the whole dish ("burger" for a burger),
    # as opposed to a component ("lettuce"). Decides MAJOR vs MINOR claims.
    is_primary = Column(Boolean, default=False, nullable=False)
    # Whether a customer may ask for this to be left out at order time. A bun
    # is not removable from a burger; tomato is.
    is_removable = Column(Boolean, default=False, nullable=False)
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
    exclusions = relationship(
        "OrderItemExclusion", back_populates="order_item", cascade="all, delete-orphan"
    )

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
    sha256_hash = Column(String(64), nullable=False, index=True)
    capture_source = Column(String(20), default=CaptureSource.CAMERA.value, nullable=False)
    # DINOv2 features are precomputed at upload (photos exist hours before any
    # complaint) and written to a float16 .pt file beside the photo. Only the
    # path lives here: the tensors are ~1.5 MB each and must not enter the DB.
    embedding_path = Column(String(500), nullable=True)
    # Sharpness and exposure measured at capture. Kept so an admin reviewing a
    # tamper dispute can see whether the baseline photograph was any good.
    quality_report = Column(JSON, nullable=True)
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
    conversation_id = Column(
        String(36), ForeignKey("complaint_conversations.id"), nullable=True, index=True
    )
    category = Column(String(50), nullable=False, index=True)
    affected_order_item_id = Column(String(36), ForeignKey("order_items.id"), nullable=True)
    description = Column(Text, nullable=False)
    status = Column(String(50), default=ComplaintStatus.PENDING.value, nullable=False, index=True)
    # Set only when status is CLOSED. See enums.ClosureReason.
    closure_reason = Column(String(50), nullable=True)
    # MINOR (an ingredient) or MAJOR (a whole line item). Decided
    # deterministically from the order, never by the LLM.
    claim_magnitude = Column(String(20), nullable=True)
    # Rejections that offered a retry. See COMPLAINT_SYSTEM_DESIGN.md section 7.
    attempt_count = Column(Integer, default=0, nullable=False)
    # Whether a confident final rejection may still be sent to a person.
    #
    # Frozen at decision time rather than computed on read, deliberately: the
    # customer was *told* whether this route was open to them, and that promise
    # must not evaporate because their trust score moved afterwards. It is a
    # commitment, not a live query.
    # server_default matches the migration: the column is NOT NULL, so adding
    # it to a populated table needs one, and env.py runs with
    # compare_server_default=True -- omitting it here would make every future
    # autogenerate report a phantom change.
    human_review_eligible = Column(
        Boolean, default=False, nullable=False, server_default=false()
    )
    # Set when the customer actually asks. Null means never asked, which is
    # what both request caps are counted from.
    human_review_requested_at = Column(DateTime, nullable=True)
    # Terminal counters -- these paths close the complaint without a human.
    quality_failure_count = Column(Integer, default=0, nullable=False)
    duplicate_count = Column(Integer, default=0, nullable=False)
    scene_mismatch_count = Column(Integer, default=0, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    order = relationship("Order", back_populates="complaints")
    customer = relationship("CustomerProfile", back_populates="complaints")
    affected_order_item = relationship("OrderItem")
    conversation = relationship("ComplaintConversation", back_populates="complaints")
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
    # Indexed: duplicate detection is a lookup on this column across all
    # complaint evidence (never order evidence -- see design doc section 12).
    sha256_hash = Column(String(64), nullable=False, index=True)
    capture_source = Column(String(20), default=CaptureSource.CAMERA.value, nullable=False)
    embedding_path = Column(String(500), nullable=True)
    attempt_number = Column(Integer, default=1, nullable=False)
    quality_report = Column(JSON, nullable=True)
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
    # Which party the evidence held responsible. See enums.FaultParty.
    #
    # Nullable on purpose, and the null is not laziness: rows written before
    # this column existed have no answer, and inventing one by re-deriving
    # fault from a stored decision would put a guess in a financial ledger.
    # NULL means "not recorded", "NONE" means "attributed to nobody".
    #
    # Indexed because the question it answers is aggregate -- how much was
    # charged back to couriers this month -- not per-row.
    fault_party = Column(String(30), nullable=True, index=True)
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

# ---------------------------------------------------------------------------
# 21. ComplaintConversations
#
# The chatbot intake. A conversation is created when the customer opens the
# chat on an order, before any Complaint row exists, so conversations that are
# never completed (a missed capture window, a closed-out attempt) still leave a
# record the admin can see. See docs/COMPLAINT_SYSTEM_DESIGN.md section 3.
# ---------------------------------------------------------------------------
class ComplaintConversation(Base):
    __tablename__ = "complaint_conversations"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    order_id = Column(String(36), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    customer_id = Column(String(36), ForeignKey("customer_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    status = Column(String(50), default=ConversationStatus.ACTIVE.value, nullable=False, index=True)
    step = Column(String(40), default=ConversationStep.AWAITING_CATEGORY.value, nullable=False)
    # What the orchestrator worked out from the dialogue. Advisory only: the
    # LLM never decides an outcome or an amount.
    selected_category = Column(String(50), nullable=True)
    selected_order_item_id = Column(String(36), ForeignKey("order_items.id"), nullable=True)
    customer_description = Column(Text, nullable=True)
    llm_model = Column(String(100), nullable=True)
    llm_routing = Column(JSON, nullable=True)
    closure_reason = Column(String(50), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    order = relationship("Order")
    customer = relationship("CustomerProfile")
    selected_order_item = relationship("OrderItem")
    messages = relationship(
        "ConversationMessage",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="ConversationMessage.created_at",
    )
    capture_tokens = relationship(
        "CaptureToken", back_populates="conversation", cascade="all, delete-orphan"
    )
    complaints = relationship("Complaint", back_populates="conversation")


# ---------------------------------------------------------------------------
# 22. ConversationMessages
#
# Every turn of the dialogue, persisted so the admin sees the full transcript
# alongside the photos when a complaint is escalated.
# ---------------------------------------------------------------------------
class ConversationMessage(Base):
    __tablename__ = "conversation_messages"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    conversation_id = Column(
        String(36), ForeignKey("complaint_conversations.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    role = Column(String(20), nullable=False)          # enums.MessageRole
    message_type = Column(String(30), nullable=False)  # enums.MessageType
    content = Column(Text, nullable=False)
    # Options to render, item lists, verdict detail, quality failure reasons.
    payload = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    conversation = relationship("ComplaintConversation", back_populates="messages")


# ---------------------------------------------------------------------------
# 23. CaptureTokens
#
# Server-side enforcement of the capture window. Issued when the customer opens
# the camera, bound to one conversation and one attempt, single use, expiring
# after the configured window (default 30s).
#
# This exists because camera-only capture is a browser rule, not a server rule:
# without it anyone can POST an arbitrary file to the complaint endpoint with
# their session cookie. See docs/COMPLAINT_SYSTEM_DESIGN.md section 12.
# ---------------------------------------------------------------------------
class CaptureToken(Base):
    __tablename__ = "capture_tokens"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    conversation_id = Column(
        String(36), ForeignKey("complaint_conversations.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    # Only the hash is stored, never the token itself.
    token_hash = Column(String(64), unique=True, nullable=False, index=True)
    attempt_number = Column(Integer, default=1, nullable=False)
    issued_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)

    conversation = relationship("ComplaintConversation", back_populates="capture_tokens")


# ---------------------------------------------------------------------------
# 24. FraudEvents
#
# Append-only trust ledger. Every complaint writes one row per party --
# customer, delivery partner and restaurant -- whatever the outcome, including
# zero and positive deltas, so the history has no gaps.
#
# The score cached on each profile is derived from these rows. Deltas come from
# fixed rules only (settings_service.FRAUD_WEIGHTS); no model confidence and no
# LLM output ever feeds the arithmetic. Only an admin may alter a score, and
# that writes a MANUAL_ADJUSTMENT row plus an AdminAuditLog entry.
#
# subject_id is intentionally not a foreign key: it points at a customer
# profile, a delivery partner profile or a restaurant depending on
# subject_type.
# ---------------------------------------------------------------------------
class FraudEvent(Base):
    __tablename__ = "fraud_events"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    subject_type = Column(String(30), nullable=False, index=True)  # FraudSubjectType
    subject_id = Column(String(36), nullable=False, index=True)
    event_type = Column(String(60), nullable=False, index=True)    # FraudEventType
    delta = Column(Numeric(6, 2), nullable=False)
    score_before = Column(Numeric(5, 2), nullable=False)
    score_after = Column(Numeric(5, 2), nullable=False)
    reason = Column(String(500), nullable=False)
    complaint_id = Column(String(36), ForeignKey("complaints.id"), nullable=True, index=True)
    order_id = Column(String(36), ForeignKey("orders.id"), nullable=True, index=True)
    # Set only on MANUAL_ADJUSTMENT.
    adjusted_by_user_id = Column(String(36), ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    complaint = relationship("Complaint")
    order = relationship("Order")
    adjusted_by_user = relationship("User")

    __table_args__ = (
        Index("ix_fraud_events_subject", "subject_type", "subject_id", "created_at"),
    )


# ---------------------------------------------------------------------------
# 26. ScoreAppeals
#
# A party contesting a decision or a penalty -- NOT contesting "my score".
#
# Design doc section 8 rule 5 makes trust scores admin-visible only, because a
# visible score is a gameable one: a courier who knows they sit at 52 against a
# floor of 50 knows exactly how much room they have. An appeal against a number
# the appellant is not allowed to see would contradict that outright.
#
# So an appeal targets a specific **event**: "this complaint was wrongly
# rejected", "this confirmed fault was not ours", "this tamper flag was wrong".
# The admin sees the score and adjusts it; the appellant never learns it. That
# keeps rule 5 intact and still gives all three parties a real route, which
# also closes the old gap where restaurants had no way to contest anything.
# ---------------------------------------------------------------------------
class ScoreAppeal(Base):
    __tablename__ = "score_appeals"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    # Which party is appealing. FraudSubjectType, matching fraud_events.
    subject_type = Column(String(30), nullable=False, index=True)
    subject_id = Column(String(36), nullable=False, index=True)
    # Who filed it, for the audit trail -- a restaurant has several staff.
    raised_by_user_id = Column(String(36), ForeignKey("users.id"), nullable=False)

    # What is being contested. At least one must be set, enforced in the
    # service: an appeal against nothing in particular is an appeal against
    # the score, which is exactly what rule 5 forbids.
    fraud_event_id = Column(
        String(36), ForeignKey("fraud_events.id"), nullable=True, index=True
    )
    complaint_id = Column(
        String(36), ForeignKey("complaints.id"), nullable=True, index=True
    )

    reason = Column(Text, nullable=False)
    status = Column(
        String(20), default=AppealStatus.OPEN.value, nullable=False, index=True
    )

    decided_by_user_id = Column(String(36), ForeignKey("users.id"), nullable=True)
    decision_note = Column(Text, nullable=True)
    decided_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    raised_by_user = relationship("User", foreign_keys=[raised_by_user_id])
    decided_by_user = relationship("User", foreign_keys=[decided_by_user_id])
    fraud_event = relationship("FraudEvent")
    complaint = relationship("Complaint")

    __table_args__ = (
        # The admin queue reads open appeals oldest-first; the per-subject
        # index serves both the "one open appeal" check and the cooldown.
        Index("ix_score_appeals_subject", "subject_type", "subject_id", "created_at"),
    )


# ---------------------------------------------------------------------------
# 25. OrderItemExclusions
#
# "No spring onion" as structured data rather than prose in
# special_instructions, which nothing can check.
#
# This is what makes the strongest verification in the system possible: if a
# customer excluded an ingredient and the detector *finds* it in the complaint
# photograph, that is a positive detection. Unlike a missing ingredient --
# where failing to see something proves nothing -- presence is provable, so the
# claim needs no trust score, no goodwill path and no human.
# ---------------------------------------------------------------------------
class OrderItemExclusion(Base):
    __tablename__ = "order_item_exclusions"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    order_item_id = Column(
        String(36), ForeignKey("order_items.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    # A detector class name, validated against the dish's removable mappings
    # when the order is placed.
    excluded_ingredient_or_class = Column(String(100), nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "order_item_id", "excluded_ingredient_or_class",
            name="uq_order_item_exclusion"
        ),
    )

    order_item = relationship("OrderItem", back_populates="exclusions")
