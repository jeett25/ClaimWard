from enum import Enum

class UserRole(str, Enum):
    CUSTOMER = "CUSTOMER"
    RESTAURANT = "RESTAURANT"
    DELIVERY_PARTNER = "DELIVERY_PARTNER"
    ADMIN = "ADMIN"

class OrderStatus(str, Enum):
    PLACED = "PLACED"
    RESTAURANT_ACCEPTED = "RESTAURANT_ACCEPTED"
    PREPARING = "PREPARING"
    READY_FOR_DISPATCH = "READY_FOR_DISPATCH"
    ASSIGNED = "ASSIGNED"
    PICKED_UP = "PICKED_UP"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"

class EvidenceType(str, Enum):
    RESTAURANT_DISPATCH = "RESTAURANT_DISPATCH"
    DELIVERY_COMPLETION = "DELIVERY_COMPLETION"
    CUSTOMER_COMPLAINT = "CUSTOMER_COMPLAINT"

class CaptureSource(str, Enum):
    """How an evidence photo entered the system.

    Live camera capture is the only path in normal use. DEV_UPLOAD is recorded
    when the development file-upload escape hatch is used, so a reviewer can
    always tell demo evidence from real evidence.
    """
    CAMERA = "CAMERA"
    DEV_UPLOAD = "DEV_UPLOAD"

class ComplaintCategory(str, Enum):
    MISSING_FOOD_ITEM = "MISSING_FOOD_ITEM"
    INCORRECT_FOOD_ITEM = "INCORRECT_FOOD_ITEM"
    QUANTITY_SHORTAGE = "QUANTITY_SHORTAGE"
    FOOD_SPILLAGE = "FOOD_SPILLAGE"
    FOREIGN_OBJECT = "FOREIGN_OBJECT"
    DAMAGED_PACKAGING = "DAMAGED_PACKAGING"
    OTHER = "OTHER"

class ComplaintStatus(str, Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    # Rejected once, with one more photo attempt still available. An
    # intermediate state, not an outcome: no money has moved and no trust
    # penalty has been written yet. It counts as OPEN, so the order stays
    # locked to this complaint rather than letting a second one be filed
    # alongside the retry. See COMPLAINT_SYSTEM_DESIGN.md section 7.
    AWAITING_RETRY = "AWAITING_RETRY"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    GOODWILL_RESOLVED = "GOODWILL_RESOLVED"
    ESCALATED = "ESCALATED"
    MANUAL_REVIEW = "MANUAL_REVIEW"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"

class ClosureReason(str, Enum):
    """Why a complaint terminated without reaching a human.

    See docs/COMPLAINT_SYSTEM_DESIGN.md section 7: these paths deliberately end
    themselves so that the admin queue does not become the default route.
    """
    TIMER_EXPIRED = "TIMER_EXPIRED"
    DUPLICATE_EVIDENCE = "DUPLICATE_EVIDENCE"
    QUALITY_FAILURE = "QUALITY_FAILURE"
    SCENE_MISMATCH = "SCENE_MISMATCH"
    # The complaint is not one of the four things any model here can check -- a
    # late delivery, a billing query, anything else. Added 2026-12-04.
    #
    # It closes the *conversation* only: no complaint record is ever created on
    # this path, so nothing is written against anybody. It exists as a reason so
    # an admin can tell "we declined this as out of scope" apart from a customer
    # who simply wandered off, which matters for the drop-off view in section 3.
    #
    # Both `complaints.closure_reason` and
    # `complaint_conversations.closure_reason` are String(50) rather than a
    # database enum, so adding a value needs no migration.
    OUT_OF_SCOPE = "OUT_OF_SCOPE"

class DecisionStatus(str, Enum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    GOODWILL = "GOODWILL"
    ESCALATED = "ESCALATED"
    MANUAL_REVIEW = "MANUAL_REVIEW"

class IngredientMeasurement(str, Enum):
    """How an ingredient is checked in a photograph.

    COUNTED   - discrete items you can count: gulab jamun, roti, patties.
                A shortfall is meaningful ("6 of 8 arrived") and can be
                refunded proportionally.
    PRESENCE  - garnishes, sauces, grated or scattered ingredients: spring
                onion, cilantro, sauce. No sensible number exists, so only
                "is it there at all" is asked. The detector emits an arbitrary
                number of boxes for these, which makes counting them noise.
    """
    COUNTED = "COUNTED"
    PRESENCE = "PRESENCE"


class ClaimMagnitude(str, Enum):
    """Decided deterministically, never by the LLM.

    MAJOR  - the claim matches an order line item (a whole dish missing).
    MINOR  - the claim matches an ingredient class inside a line (no cheese).
    """
    MINOR = "MINOR"
    MAJOR = "MAJOR"

class RefundStatus(str, Enum):
    RECOMMENDED = "RECOMMENDED"
    APPROVED = "APPROVED"
    RECORDED = "RECORDED"
    PROCESSED = "PROCESSED"

class AssignmentStatus(str, Enum):
    OFFERED = "OFFERED"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    COMPLETED = "COMPLETED"

# ---------------------------------------------------------------------------
# Complaint conversation
# ---------------------------------------------------------------------------

class ConversationStatus(str, Enum):
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    ABANDONED = "ABANDONED"
    CLOSED = "CLOSED"

class ConversationStep(str, Enum):
    """Where a complaint conversation has got to.

    Held explicitly rather than inferred from the messages, so a resumed or
    inspected conversation always has one unambiguous next action.
    """
    AWAITING_CATEGORY = "AWAITING_CATEGORY"
    AWAITING_ITEM = "AWAITING_ITEM"
    # Retired 2026-12-04: the description is now collected on the item step, in
    # the same reply, so the customer answers two prompts before the camera
    # rather than three. Nothing sets this any more.
    #
    # Kept in the enum rather than deleted so a conversation persisted
    # mid-flight by an older build still deserialises and can finish -- the
    # reply handler accepts it as a synonym for the follow-up step. Safe to
    # remove once no `complaint_conversations.step` row holds it.
    AWAITING_DESCRIPTION = "AWAITING_DESCRIPTION"
    AWAITING_FOLLOWUP = "AWAITING_FOLLOWUP"
    AWAITING_PHOTO = "AWAITING_PHOTO"
    COMPLETED = "COMPLETED"
    CLOSED = "CLOSED"


class MessageRole(str, Enum):
    BOT = "BOT"
    CUSTOMER = "CUSTOMER"
    SYSTEM = "SYSTEM"

class MessageType(str, Enum):
    """Drives how the chat UI renders a message."""
    TEXT = "TEXT"
    OPTIONS = "OPTIONS"
    ITEM_PICKER = "ITEM_PICKER"
    CAMERA_PROMPT = "CAMERA_PROMPT"
    QUALITY_RETAKE = "QUALITY_RETAKE"
    VERDICT = "VERDICT"
    CLOSURE = "CLOSURE"

# ---------------------------------------------------------------------------
# Trust / fraud scoring
# ---------------------------------------------------------------------------

class FraudSubjectType(str, Enum):
    CUSTOMER = "CUSTOMER"
    DELIVERY_PARTNER = "DELIVERY_PARTNER"
    RESTAURANT = "RESTAURANT"


class AppealStatus(str, Enum):
    """Where a score appeal has got to.

    UPHELD means the appellant was right and the admin adjusted the score.
    REJECTED means the original decision stands. Both are terminal, and both
    start the cooldown before the same subject may appeal again -- see
    COMPLAINT_SYSTEM_DESIGN.md section 8.
    """
    OPEN = "OPEN"
    UPHELD = "UPHELD"
    REJECTED = "REJECTED"


class FaultParty(str, Enum):
    """Who the evidence holds responsible for a confirmed problem.

    Until now this lived only as a bare string on the in-memory Decision and
    was discarded once the trust ledger had been written. It is persisted on
    `refund_transactions` from Phase 1c, because *who pays* is the question the
    whole three-photo chain exists to answer: a real platform debits the
    courier's settlement for a package opened in transit and the restaurant's
    for one that left the kitchen already wrong.

    NONE is meaningful rather than missing -- the models ran and attributed
    nobody, which is different from a refund recorded before this column
    existed (NULL) or an admin override that did not state a party.
    """
    RESTAURANT = "RESTAURANT"
    DELIVERY_PARTNER = "DELIVERY_PARTNER"
    CUSTOMER = "CUSTOMER"
    NONE = "NONE"

class FraudEventType(str, Enum):
    """Every complaint writes one event per party, whatever the outcome.

    One event type per *outcome*, not per party: a single outcome moves all
    three parties at once and in different directions, so the deltas live in
    settings_service.FRAUD_EVENT_DELTAS as a three-column matrix. No model
    confidence and no LLM output ever feeds the arithmetic.
    """
    # Complaint upheld
    RESTAURANT_FAULT_FOREIGN_OBJECT = "RESTAURANT_FAULT_FOREIGN_OBJECT"
    RESTAURANT_FAULT_MISSING_ITEM = "RESTAURANT_FAULT_MISSING_ITEM"
    RESTAURANT_FAULT_SPILLAGE = "RESTAURANT_FAULT_SPILLAGE"
    TAMPER_IN_TRANSIT = "TAMPER_IN_TRANSIT"

    # Complaint refuted
    CLAIM_PROVEN_FALSE = "CLAIM_PROVEN_FALSE"
    CHANGED_AFTER_HANDOVER = "CHANGED_AFTER_HANDOVER"

    # Unverifiable (ingredient model only)
    GOODWILL_FIRST = "GOODWILL_FIRST"
    GOODWILL_REPEAT = "GOODWILL_REPEAT"
    UNVERIFIABLE_MAJOR_PAID = "UNVERIFIABLE_MAJOR_PAID"

    # Evidence integrity
    DUPLICATE_EVIDENCE_WARNING = "DUPLICATE_EVIDENCE_WARNING"
    DUPLICATE_EVIDENCE_CLOSED = "DUPLICATE_EVIDENCE_CLOSED"
    SCENE_MISMATCH_WARNING = "SCENE_MISMATCH_WARNING"
    SCENE_MISMATCH_CLOSED = "SCENE_MISMATCH_CLOSED"

    # Neutral / bookkeeping
    INCONCLUSIVE = "INCONCLUSIVE"
    PENDING_REVIEW = "PENDING_REVIEW"
    # A rejection that offered another photo attempt. Written with a delta of
    # zero: the ledger stays complete and append-only, but a claim that is
    # still in progress must not move anyone's score. The real event is written
    # when the complaint reaches a terminal outcome -- so a customer whose
    # first photo was poor but whose claim was genuine is never penalised for
    # it. Same reasoning as PENDING_REVIEW above.
    RETRY_OFFERED = "RETRY_OFFERED"
    # Scheduled recovery toward 100. Delta is computed per subject from the
    # admin settings, not fixed, so it is always passed as delta_override.
    PERIODIC_REFRESH = "PERIODIC_REFRESH"
    COMPLAINT_ABANDONED = "COMPLAINT_ABANDONED"
    CLEAN_ORDER = "CLEAN_ORDER"

    # Admin
    ADMIN_OVERTURNED_APPROVAL = "ADMIN_OVERTURNED_APPROVAL"
    MANUAL_ADJUSTMENT = "MANUAL_ADJUSTMENT"

class TrustBand(str, Enum):
    TRUSTED = "TRUSTED"
    WATCH = "WATCH"
    HIGH_RISK = "HIGH_RISK"
