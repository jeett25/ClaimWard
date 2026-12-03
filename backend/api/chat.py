"""The complaint conversation.

Replaces the old static complaint form. The customer picks the order, answers a
short dialogue, and takes one timed photograph; the models and the decision
engine do the rest.

The LLM shapes the conversation only. Every step that matters -- which model
runs, what the photo is checked against, what the verdict is, whether money
moves -- is decided by code that never reads its output.
"""
from __future__ import annotations

import io
import logging
from typing import Any, Dict, List, Optional

from fastapi import (
    APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
)
from PIL import Image
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.api.deps import require_roles
from backend.database.session import get_db
from backend.models.entities import (
    ComplaintConversation, ConversationMessage, CustomerProfile, Order, OrderItem,
)
from backend.models.enums import (
    CaptureSource, ClosureReason, ComplaintCategory, ComplaintStatus,
    ConversationStatus, ConversationStep, MessageRole, MessageType, UserRole,
)
from backend.schemas.complaint import ComplaintCreate
from backend.core.ratelimit import limiter, CHAT_LIMIT
from backend.services import (
    capture_token_service, complaint_service, evidence_report, llm_orchestrator,
    settings_service,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/customer/chat", tags=["Complaint Assistant"])

GREETING = "Hi — sorry to hear something went wrong. What was the problem?"

# Four options, not five. "The package was tampered with" is deliberately not
# offered: the package chain runs on every complaint before the category model,
# so tampering is detected whether or not the customer thought to claim it --
# and a customer reporting a missing item has no way of knowing whether the
# package was opened in transit.
CATEGORY_OPTIONS = [
    {"value": ComplaintCategory.MISSING_FOOD_ITEM.value, "label": "An item was missing"},
    {"value": ComplaintCategory.FOOD_SPILLAGE.value, "label": "The food was spilled"},
    {"value": ComplaintCategory.FOREIGN_OBJECT.value, "label": "There was something in the food"},
    {"value": ComplaintCategory.OTHER.value, "label": "Something else"},
]

CATEGORY_PHOTO_HINT = {
    ComplaintCategory.MISSING_FOOD_ITEM.value: "Lay the whole meal out and photograph it from above.",
    ComplaintCategory.QUANTITY_SHORTAGE.value: "Photograph everything you received together, in one shot.",
    ComplaintCategory.INCORRECT_FOOD_ITEM.value: "Photograph the dish so the problem is clearly visible.",
    ComplaintCategory.FOOD_SPILLAGE.value: "Photograph the container and the spill together.",
    ComplaintCategory.FOREIGN_OBJECT.value: "Take a close-up photo focused on what you found.",
    ComplaintCategory.DAMAGED_PACKAGING.value: "Photograph the outside of the package, including the seal.",
}


# ---------------------------------------------------------------------------
# Payloads
# ---------------------------------------------------------------------------

class StartRequest(BaseModel):
    order_id: str


class ReplyRequest(BaseModel):
    category: Optional[str] = None
    order_item_id: Optional[str] = None
    text: Optional[str] = Field(default=None, max_length=2000)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _say(
    db: Session,
    conversation: ComplaintConversation,
    content: str,
    message_type: MessageType = MessageType.TEXT,
    payload: Optional[Dict[str, Any]] = None,
    role: MessageRole = MessageRole.BOT,
) -> ConversationMessage:
    message = ConversationMessage(
        conversation_id=conversation.id,
        role=role.value,
        message_type=message_type.value,
        content=content,
        payload=payload,
    )
    db.add(message)
    return message


def _serialise(conversation: ComplaintConversation, db: Session) -> Dict[str, Any]:
    return {
        "conversation_id": conversation.id,
        "order_id": conversation.order_id,
        "status": conversation.status,
        "step": conversation.step,
        "capture_window_seconds": settings_service.get_int(
            db, settings_service.CAPTURE_WINDOW_SECONDS, 30
        ),
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "message_type": m.message_type,
                "content": m.content,
                "payload": m.payload,
                "created_at": m.created_at,
            }
            for m in conversation.messages
        ],
    }


def _load(db: Session, conversation_id: str, user) -> ComplaintConversation:
    profile = db.query(CustomerProfile).filter(CustomerProfile.user_id == user.id).first()
    conversation = (
        db.query(ComplaintConversation)
        .filter(ComplaintConversation.id == conversation_id)
        .first()
    )
    if conversation is None or profile is None or conversation.customer_id != profile.id:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conversation


def _order_summary(order: Order) -> str:
    lines = []
    for item in order.items:
        excluded = [e.excluded_ingredient_or_class for e in item.exclusions]
        suffix = f" (ordered without {', '.join(excluded)})" if excluded else ""
        lines.append(f"- {item.quantity}x {item.item_name}{suffix}")
    return "\n".join(lines)


def _allowed_ingredients(order: Order, order_item_id: Optional[str]) -> List[str]:
    """Detector classes relevant to the complaint, for the LLM to choose from."""
    names: List[str] = []
    for item in order.items:
        if order_item_id and item.id != order_item_id:
            continue
        if item.menu_item is None:
            continue
        for mapping in item.menu_item.detection_mappings:
            if mapping.expected_ingredient_or_class not in names:
                names.append(mapping.expected_ingredient_or_class)
    return names


def _item_options(order: Order) -> List[Dict[str, Any]]:
    return [
        {
            "value": item.id,
            "label": f"{item.quantity}x {item.item_name}",
            "excluded": [e.excluded_ingredient_or_class for e in item.exclusions],
        }
        for item in order.items
    ]


def _ask_for_photo(db: Session, conversation: ComplaintConversation) -> None:
    window = settings_service.get_int(db, settings_service.CAPTURE_WINDOW_SECONDS, 30)
    hint = CATEGORY_PHOTO_HINT.get(
        conversation.selected_category or "", "Photograph the problem clearly."
    )
    conversation.step = ConversationStep.AWAITING_PHOTO.value
    _say(
        db, conversation,
        f"Now I need one live photo. {hint} I will also compare your package "
        f"against the photos taken when it was packed and delivered. You will "
        f"have {window} seconds once the camera opens — if the time runs out the "
        f"complaint is cancelled and you would need to start again.",
        MessageType.CAMERA_PROMPT,
        {"capture_window_seconds": window, "hint": hint},
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/start")
def start_conversation(
    req: StartRequest,
    current_user=Depends(require_roles([UserRole.CUSTOMER.value])),
    db: Session = Depends(get_db),
):
    profile = db.query(CustomerProfile).filter(
        CustomerProfile.user_id == current_user.id
    ).first()
    if profile is None:
        raise HTTPException(status_code=403, detail="Customer profile not found.")

    order = db.query(Order).filter(Order.id == req.order_id).first()
    if order is None or order.customer_id != profile.id:
        raise HTTPException(status_code=404, detail="Order not found.")
    allowed, blocked_reason = complaint_service.complaint_eligibility(db, order)
    if not allowed:
        raise HTTPException(status_code=400, detail=blocked_reason)

    conversation = ComplaintConversation(
        order_id=order.id,
        customer_id=profile.id,
        status=ConversationStatus.ACTIVE.value,
        step=ConversationStep.AWAITING_CATEGORY.value,
    )
    db.add(conversation)
    db.flush()

    _say(db, conversation, GREETING, MessageType.OPTIONS, {"options": CATEGORY_OPTIONS})
    db.commit()
    db.refresh(conversation)
    return _serialise(conversation, db)


@router.post("/{conversation_id}/reply")
@limiter.limit(CHAT_LIMIT)
def reply(
    request: Request,
    conversation_id: str,
    req: ReplyRequest,
    current_user=Depends(require_roles([UserRole.CUSTOMER.value])),
    db: Session = Depends(get_db),
):
    conversation = _load(db, conversation_id, current_user)
    if conversation.status != ConversationStatus.ACTIVE.value:
        raise HTTPException(status_code=400, detail="This conversation has already ended.")

    order = conversation.order
    step = conversation.step

    # --- the customer picked a problem type -------------------------------
    if step == ConversationStep.AWAITING_CATEGORY.value:
        if not req.category:
            raise HTTPException(status_code=400, detail="Please choose one of the options.")

        conversation.selected_category = req.category
        _say(db, conversation,
             next((o["label"] for o in CATEGORY_OPTIONS if o["value"] == req.category), req.category),
             MessageType.TEXT, role=MessageRole.CUSTOMER)

        conversation.step = ConversationStep.AWAITING_ITEM.value
        _say(db, conversation, "Which item was affected?",
             MessageType.ITEM_PICKER, {"options": _item_options(order)})

    # --- the customer picked a dish ---------------------------------------
    elif step == ConversationStep.AWAITING_ITEM.value:
        if req.order_item_id:
            item = db.query(OrderItem).filter(
                OrderItem.id == req.order_item_id, OrderItem.order_id == order.id
            ).first()
            if item is None:
                raise HTTPException(status_code=400, detail="That item is not on this order.")
            conversation.selected_order_item_id = item.id
            _say(db, conversation, f"{item.quantity}x {item.item_name}",
                 MessageType.TEXT, role=MessageRole.CUSTOMER)
        else:
            _say(db, conversation, "The whole order", MessageType.TEXT, role=MessageRole.CUSTOMER)

        conversation.step = ConversationStep.AWAITING_DESCRIPTION.value
        _say(db, conversation, "Can you describe what happened in your own words?")

    # --- free text, routed by the assistant -------------------------------
    elif step in (
        ConversationStep.AWAITING_DESCRIPTION.value,
        ConversationStep.AWAITING_FOLLOWUP.value,
    ):
        text = (req.text or "").strip()
        if not text:
            raise HTTPException(status_code=400, detail="Please describe what happened.")

        _say(db, conversation, text, MessageType.TEXT, role=MessageRole.CUSTOMER)
        combined = " ".join(filter(None, [conversation.customer_description, text]))
        conversation.customer_description = combined[:2000]

        selected_item = next(
            (i for i in order.items if i.id == conversation.selected_order_item_id), None
        )
        allowed = _allowed_ingredients(order, conversation.selected_order_item_id)

        routing = llm_orchestrator.route_complaint(
            order_summary=_order_summary(order),
            allowed_ingredients=allowed,
            selected_category=conversation.selected_category,
            selected_item=selected_item.item_name if selected_item else None,
            description=conversation.customer_description,
            history=[
                {"role": "user" if m.role == MessageRole.CUSTOMER.value else "assistant",
                 "content": m.content}
                for m in conversation.messages
            ],
        )

        conversation.llm_model = routing.model
        conversation.llm_routing = {
            "category": routing.category,
            "claimed_ingredients": routing.claimed_ingredients,
            "needs_followup": routing.needs_followup,
            "on_topic": routing.on_topic,
            "source": routing.source,
            "error": routing.error,
        }

        # Off-topic, or one essential detail missing. Only ever asked once:
        # a second unanswered follow-up would be an interrogation.
        if (not routing.on_topic or routing.needs_followup) and \
                step == ConversationStep.AWAITING_DESCRIPTION.value:
            conversation.step = ConversationStep.AWAITING_FOLLOWUP.value
            _say(db, conversation, routing.reply or routing.followup_question)
            if routing.followup_question and routing.followup_question != routing.reply:
                _say(db, conversation, routing.followup_question)
        else:
            if routing.category in llm_orchestrator.ROUTABLE_CATEGORIES:
                conversation.selected_category = routing.category
            _say(db, conversation, routing.reply)
            _ask_for_photo(db, conversation)

    else:
        raise HTTPException(
            status_code=400,
            detail="There is nothing to answer at this point in the conversation.",
        )

    db.commit()
    db.refresh(conversation)
    return _serialise(conversation, db)


@router.post("/{conversation_id}/capture-token")
def request_capture_token(
    conversation_id: str,
    current_user=Depends(require_roles([UserRole.CUSTOMER.value])),
    db: Session = Depends(get_db),
):
    """Open the capture window. The server, not the browser, holds the clock."""
    conversation = _load(db, conversation_id, current_user)
    if conversation.status != ConversationStatus.ACTIVE.value:
        raise HTTPException(status_code=400, detail="This conversation has already ended.")
    if conversation.step != ConversationStep.AWAITING_PHOTO.value:
        raise HTTPException(status_code=400, detail="The conversation is not ready for a photo yet.")

    token, window, expires_at = capture_token_service.issue(
        db, conversation, attempt_number=len(conversation.capture_tokens) + 1
    )
    return {
        "capture_token": token,
        "capture_window_seconds": window,
        "expires_at": expires_at,
    }


@router.post("/{conversation_id}/photo")
async def submit_photo(
    conversation_id: str,
    photo: UploadFile = File(...),
    capture_token: str = Form(...),
    capture_source: str = Form(CaptureSource.CAMERA.value),
    current_user=Depends(require_roles([UserRole.CUSTOMER.value])),
    db: Session = Depends(get_db),
):
    """Take the photo, run the checks, and give the customer the verdict."""
    conversation = _load(db, conversation_id, current_user)
    if conversation.status != ConversationStatus.ACTIVE.value:
        raise HTTPException(status_code=400, detail="This conversation has already ended.")
    if conversation.step != ConversationStep.AWAITING_PHOTO.value:
        raise HTTPException(status_code=400, detail="The conversation is not ready for a photo yet.")

    try:
        capture_token_service.consume(db, conversation, capture_token)
    except capture_token_service.CaptureTokenError as exc:
        # A missed window ends the complaint outright: the customer starts over.
        conversation.status = ConversationStatus.ABANDONED.value
        conversation.step = ConversationStep.CLOSED.value
        conversation.closure_reason = ClosureReason.TIMER_EXPIRED.value
        _say(db, conversation, str(exc), MessageType.CLOSURE,
             {"closure_reason": ClosureReason.TIMER_EXPIRED.value})
        db.commit()
        raise HTTPException(status_code=status.HTTP_410_GONE, detail=str(exc))

    file_bytes = await photo.read()

    # A photo that cannot be analysed is a problem with the evidence, not a
    # verdict on the claim. The customer gets another go, nothing is recorded
    # against them, and no complaint exists yet to be closed.
    try:
        complaint_service.precheck_photo(db, file_bytes, photo.filename or "complaint.jpg")
    except complaint_service.PhotoRejected as rejected:
        return _handle_rejected_photo(db, conversation, rejected)

    # A second photo on a complaint that was rejected once goes down the retry
    # path, which reuses the *same* complaint. Filing a fresh one would be
    # refused by complaint_eligibility anyway -- AWAITING_RETRY is an open
    # status -- and would split the evidence and transcript across two records,
    # which is exactly what an admin reviewing an escalation needs together.
    pending_retry = next(
        (
            existing for existing in conversation.complaints
            if existing.status == ComplaintStatus.AWAITING_RETRY.value
        ),
        None,
    )

    if pending_retry is not None:
        complaint = complaint_service.process_retry_photo(
            db=db,
            customer_user=current_user,
            complaint=pending_retry,
            file_bytes=file_bytes,
            original_filename=photo.filename or "complaint.jpg",
            # The customer may have clarified the description before retrying.
            description=conversation.customer_description,
            capture_source=capture_source,
        )
    else:
        complaint = complaint_service.submit_and_process_complaint(
            db=db,
            customer_user=current_user,
            complaint_in=ComplaintCreate(
                order_id=conversation.order_id,
                category=conversation.selected_category or ComplaintCategory.OTHER.value,
                affected_order_item_id=conversation.selected_order_item_id,
                description=conversation.customer_description or "Reported through the assistant.",
            ),
            file_bytes=file_bytes,
            original_filename=photo.filename or "complaint.jpg",
            conversation=conversation,
            capture_source=capture_source,
        )

    latest = complaint.decisions[-1] if complaint.decisions else None

    # A rejection with a retry still available keeps the conversation ALIVE.
    # The customer sees the verdict and the reasoning behind it first, then may
    # submit one more photo -- which is the commonest fix for a genuine claim
    # that failed, since the usual cause is a poor photograph rather than a
    # false report. Nothing has been recorded against them yet.
    if complaint.status == ComplaintStatus.AWAITING_RETRY.value:
        conversation.step = ConversationStep.AWAITING_PHOTO.value
        _say(
            db, conversation,
            latest.explanation if latest else "That photo did not confirm the problem.",
            MessageType.VERDICT,
            {
                "complaint_id": complaint.id,
                "complaint_number": complaint.complaint_number,
                "status": complaint.status,
                "decision": latest.decision if latest else None,
                "refund_amount": "0.00",
                "retry_available": True,
                "attempt": complaint.attempt_count,
                "reasoning": evidence_report.reasoning_lines(complaint),
            },
        )
        db.commit()
        db.refresh(conversation)
        result = _serialise(conversation, db)
        result["complaint"] = {
            "id": complaint.id,
            "complaint_number": complaint.complaint_number,
            "status": complaint.status,
            "closure_reason": complaint.closure_reason,
            "retry_available": True,
            "attempt": complaint.attempt_count,
        }
        return result

    # The link lives on the complaint (complaint.conversation_id), set when it
    # was created, so the admin can open the transcript from either side.
    conversation.status = ConversationStatus.COMPLETED.value
    conversation.step = ConversationStep.COMPLETED.value

    _say(
        db, conversation,
        latest.explanation if latest else "Your complaint has been recorded.",
        MessageType.VERDICT,
        {
            "complaint_id": complaint.id,
            "complaint_number": complaint.complaint_number,
            "status": complaint.status,
            "decision": latest.decision if latest else None,
            "refund_amount": str(latest.recommended_refund_amount) if latest else "0.00",
        },
    )
    db.commit()
    db.refresh(conversation)

    result = _serialise(conversation, db)
    result["complaint"] = {
        "id": complaint.id,
        "complaint_number": complaint.complaint_number,
        "status": complaint.status,
        "closure_reason": complaint.closure_reason,
    }
    return result


def _handle_rejected_photo(
    db: Session, conversation: ComplaintConversation, rejected
) -> Dict[str, Any]:
    """Offer another photograph, or give up after too many.

    Retakes are counted from the transcript rather than a column, so the number
    of attempts is always consistent with what the customer can actually see.

    A reused photograph gets one warning only: with camera-only capture a
    duplicate cannot really happen by accident.
    """
    is_duplicate = rejected.code == "DUPLICATE_EVIDENCE"

    previous = sum(
        1 for m in conversation.messages
        if m.message_type == MessageType.QUALITY_RETAKE.value
        and (m.payload or {}).get("code") == rejected.code
    )
    attempt = previous + 1

    limit = (
        2 if is_duplicate
        else settings_service.get_int(db, settings_service.MAX_QUALITY_RETAKES, 3)
    )

    if attempt >= limit:
        reason = (
            ClosureReason.DUPLICATE_EVIDENCE if is_duplicate
            else ClosureReason.QUALITY_FAILURE
        )
        conversation.status = ConversationStatus.CLOSED.value
        conversation.step = ConversationStep.CLOSED.value
        conversation.closure_reason = reason.value
        capture_token_service.expire_open_tokens(db, conversation)
        _say(
            db, conversation,
            f"{rejected.message} We could not get a usable photo, so this "
            f"complaint has been closed. You can start a new one whenever you "
            f"are ready.",
            MessageType.CLOSURE,
            {"closure_reason": reason.value},
        )
        db.commit()
        db.refresh(conversation)
        return _serialise(conversation, db)

    remaining = limit - attempt
    conversation.step = ConversationStep.AWAITING_PHOTO.value
    _say(
        db, conversation,
        f"{rejected.message} You can try again "
        f"({remaining} more {'attempt' if remaining == 1 else 'attempts'}).",
        MessageType.QUALITY_RETAKE,
        {"code": rejected.code, "attempt": attempt, "remaining": remaining},
    )
    db.commit()
    db.refresh(conversation)
    return _serialise(conversation, db)


@router.get("/{conversation_id}")
def get_conversation(
    conversation_id: str,
    current_user=Depends(require_roles([UserRole.CUSTOMER.value])),
    db: Session = Depends(get_db),
):
    return _serialise(_load(db, conversation_id, current_user), db)
