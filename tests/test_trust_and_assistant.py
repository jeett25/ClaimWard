"""Trust scoring, LLM guardrails and the chat flow."""
from decimal import Decimal

import pytest

from tests.conftest import ADMIN, CUSTOMER, login, photo_bytes


# ---------------------------------------------------------------------------
# Trust ledger
# ---------------------------------------------------------------------------

def test_every_outcome_has_deltas_for_all_three_parties():
    """A ledger with gaps cannot be used to explain a score."""
    from backend.models.enums import FraudEventType, FraudSubjectType
    from backend.services import settings_service

    for event in FraudEventType:
        deltas = settings_service.FRAUD_EVENT_DELTAS.get(event.value)
        assert deltas is not None, f"{event.value} has no deltas"
        for subject in FraudSubjectType:
            assert subject.value in deltas, f"{event.value} missing {subject.value}"


def test_an_unverifiable_outcome_costs_nobody_anything():
    """Points are only lost when something was actually established."""
    from backend.models.enums import FraudEventType, FraudSubjectType
    from backend.services import settings_service

    for event in (FraudEventType.INCONCLUSIVE, FraudEventType.PENDING_REVIEW):
        deltas = settings_service.FRAUD_EVENT_DELTAS[event.value]
        assert all(deltas[s.value] == 0.0 for s in FraudSubjectType), event.value


def test_a_disproved_claim_clears_the_other_parties():
    from backend.models.enums import FraudEventType
    from backend.services import settings_service

    deltas = settings_service.FRAUD_EVENT_DELTAS[FraudEventType.CLAIM_PROVEN_FALSE.value]
    assert deltas[settings_service.CUSTOMER] < 0
    assert deltas[settings_service.DELIVERY] > 0
    assert deltas[settings_service.RESTAURANT] > 0


def test_three_strikes_reach_high_risk(db_session):
    """-18 runs 100 -> 82 -> 64 -> 46."""
    from backend.models.enums import FraudEventType, FraudSubjectType, TrustBand
    from backend.models.entities import CustomerProfile
    from backend.services import fraud_score_service

    profile = db_session.query(CustomerProfile).first()
    original = Decimal(profile.fraud_score)

    # Start from a known score. Earlier tests in the session may already have
    # moved this customer, and the point here is the progression, not whatever
    # they happened to leave behind. Nothing is committed, so the rollback at
    # the end discards all of it.
    profile.fraud_score = Decimal("100.00")
    db_session.flush()

    bands = []
    for _ in range(3):
        fraud_score_service.record_event(
            db_session, FraudSubjectType.CUSTOMER.value, profile.id,
            FraudEventType.CLAIM_PROVEN_FALSE, "test strike",
        )
        bands.append(fraud_score_service.get_band(db_session, Decimal(profile.fraud_score)))

    assert bands == [TrustBand.TRUSTED, TrustBand.WATCH, TrustBand.HIGH_RISK], (
        f"expected 100 -> 82 -> 64 -> 46, got bands {[b.value for b in bands]}"
    )

    profile.fraud_score = original
    db_session.rollback()


def test_scores_are_clamped_and_recomputable(db_session):
    from backend.models.enums import FraudEventType, FraudSubjectType
    from backend.models.entities import CustomerProfile
    from backend.services import fraud_score_service

    profile = db_session.query(CustomerProfile).first()
    original = Decimal(profile.fraud_score)

    fraud_score_service.record_event(
        db_session, FraudSubjectType.CUSTOMER.value, profile.id,
        FraudEventType.MANUAL_ADJUSTMENT, "clamp test",
        delta_override=Decimal("-500"),
    )
    assert Decimal(profile.fraud_score) == Decimal("0.00")

    fraud_score_service.record_event(
        db_session, FraudSubjectType.CUSTOMER.value, profile.id,
        FraudEventType.MANUAL_ADJUSTMENT, "clamp test",
        delta_override=Decimal("+500"),
    )
    assert Decimal(profile.fraud_score) == Decimal("100.00")

    profile.fraud_score = original
    db_session.rollback()


def test_restaurant_penalties_are_small_enough_to_absorb(db_session):
    """A busy honest kitchen must not drift down on volume alone."""
    from backend.models.enums import FraudEventType
    from backend.services import settings_service

    earned = 200 * settings_service.FRAUD_EVENT_DELTAS[
        FraudEventType.CLEAN_ORDER.value][settings_service.RESTAURANT]
    lost = 5 * settings_service.FRAUD_EVENT_DELTAS[
        FraudEventType.RESTAURANT_FAULT_MISSING_ITEM.value][settings_service.RESTAURANT]
    assert earned + lost > 0, "200 clean orders should outweigh 5 confirmed faults"


def test_admin_can_adjust_a_score_and_it_is_recorded(client, db_session):
    from backend.models.entities import FraudEvent

    headers = login(client, *ADMIN)
    listing = client.get("/api/admin/trust", headers=headers)
    assert listing.status_code == 200
    subject = listing.json()[0]

    response = client.post("/api/admin/trust/adjust", headers=headers, json={
        "subject_type": subject["subject_type"],
        "subject_id": subject["subject_id"],
        "new_score": 55,
        "reason": "Adjusted during automated testing",
    })
    assert response.status_code == 200
    assert response.json()["score"] == 55.0

    recorded = (
        db_session.query(FraudEvent)
        .filter(FraudEvent.subject_id == subject["subject_id"],
                FraudEvent.event_type == "MANUAL_ADJUSTMENT")
        .first()
    )
    assert recorded is not None, "a manual change must leave a ledger row"


def test_a_customer_cannot_see_trust_scores(client):
    headers = login(client, *CUSTOMER)
    assert client.get("/api/admin/trust", headers=headers).status_code == 403


# ---------------------------------------------------------------------------
# LLM guardrails
# ---------------------------------------------------------------------------

def test_the_assistant_falls_back_without_a_key():
    """No key, no network: the buttons already carry enough to continue."""
    from backend.services import llm_orchestrator

    assert llm_orchestrator.is_available() is False
    routing = llm_orchestrator.route_complaint(
        "1x Hakka Noodles", ["noodles"], "FOOD_SPILLAGE", "Hakka Noodles", "it spilled"
    )
    assert routing.source == "fallback"
    assert routing.category == "FOOD_SPILLAGE"


def test_invented_ingredients_are_filtered_out_in_code():
    """The model is asked nicely; the filter is what actually enforces it."""
    from backend.services.llm_orchestrator import _validate

    routing = _validate(
        {
            "on_topic": True, "category": "MISSING_FOOD_ITEM",
            "claimed_ingredients": ["cheese", "truffle oil", "caviar"],
            "needs_followup": False, "followup_question": "", "reply": "ok",
        },
        allowed_ingredients=["cheese", "bun"],
        selected_category="MISSING_FOOD_ITEM",
    )
    assert routing.claimed_ingredients == ["cheese"]


def test_an_invented_category_falls_back_to_the_chosen_one():
    from backend.services.llm_orchestrator import _validate

    routing = _validate(
        {
            "on_topic": True, "category": "FREE_MONEY", "claimed_ingredients": [],
            "needs_followup": False, "followup_question": "", "reply": "ok",
        },
        allowed_ingredients=[], selected_category="FOOD_SPILLAGE",
    )
    assert routing.category == "FOOD_SPILLAGE"


def test_a_reply_that_promises_an_outcome_is_replaced():
    """The outcome is not the assistant's to state."""
    from backend.services.llm_orchestrator import _validate

    routing = _validate(
        {
            "on_topic": True, "category": "MISSING_FOOD_ITEM", "claimed_ingredients": [],
            "needs_followup": False, "followup_question": "",
            "reply": "Your refund of 500 rupees has been approved!",
        },
        allowed_ingredients=[], selected_category="MISSING_FOOD_ITEM",
    )
    assert "refund" not in routing.reply.lower()
    assert "approved" not in routing.reply.lower()


def test_off_topic_requests_are_refused():
    from backend.services.llm_orchestrator import OFF_TOPIC_REPLY, _validate

    routing = _validate(
        {
            "on_topic": False, "category": "UNCLEAR", "claimed_ingredients": [],
            "needs_followup": False, "followup_question": "",
            "reply": "Sure, x = 5.",
        },
        allowed_ingredients=[], selected_category="MISSING_FOOD_ITEM",
    )
    assert routing.reply == OFF_TOPIC_REPLY
    assert routing.on_topic is False


# ---------------------------------------------------------------------------
# Chat flow
# ---------------------------------------------------------------------------

def test_the_assistant_walks_through_its_steps(client, fresh_delivered_order):
    """Its own order: a refunded one is closed to further complaints."""
    order_id = fresh_delivered_order()["id"]
    headers = login(client, *CUSTOMER)

    started = client.post("/api/customer/chat/start", headers=headers,
                          json={"order_id": order_id})
    assert started.status_code == 200
    conversation = started.json()
    assert conversation["step"] == "AWAITING_CATEGORY"
    assert conversation["messages"][0]["payload"]["options"]

    conversation_id = conversation["conversation_id"]

    picked = client.post(f"/api/customer/chat/{conversation_id}/reply", headers=headers,
                         json={"category": "FOOD_SPILLAGE"})
    assert picked.json()["step"] == "AWAITING_ITEM"

    # Two prompts before the camera, not three. The dish and the description
    # arrive in ONE reply -- `AWAITING_DESCRIPTION` no longer sits between
    # them. An empty `{}` is "the whole order", so this reply carries only the
    # text, and the step goes straight to the camera.
    described = client.post(f"/api/customer/chat/{conversation_id}/reply", headers=headers,
                            json={"text": "the curry leaked all over the bag"})
    assert described.json()["step"] == "AWAITING_PHOTO"


def test_the_item_step_will_not_proceed_without_a_description(
    client, fresh_delivered_order
):
    """The description is required, and the server is what enforces it.

    It does not steer the detector -- `claimed_classes_for` derives the classes
    to check from the selected dish's menu mappings, and an excluded ingredient
    comes from the order's own exclusions. It is required because it lets the
    orchestrator correct a mis-pressed category button, and because it is the
    customer's own words in front of a reviewer on escalation.
    """
    order_id = fresh_delivered_order()["id"]
    headers = login(client, *CUSTOMER)

    conversation_id = client.post(
        "/api/customer/chat/start", headers=headers, json={"order_id": order_id}
    ).json()["conversation_id"]
    client.post(f"/api/customer/chat/{conversation_id}/reply", headers=headers,
                json={"category": "FOOD_SPILLAGE"})

    for body in ({}, {"text": "   "}):
        refused = client.post(
            f"/api/customer/chat/{conversation_id}/reply", headers=headers, json=body
        )
        assert refused.status_code == 400, refused.text

    # Still on the item step, with nothing recorded against the attempt.
    current = client.get(f"/api/customer/chat/{conversation_id}", headers=headers)
    assert current.json()["step"] == "AWAITING_ITEM"


def test_a_complaint_no_model_can_check_is_declined_not_escalated(
    client, fresh_delivered_order, db_session
):
    """A late delivery gets a friendly refusal, not a seat in the admin queue.

    `OTHER` has no entry in `ModelRegistry.get_adapter_for_category`, so it
    raised, `verification_pipeline` returned FAILED, and `decision_engine`
    turned a failed pipeline into MANUAL_REVIEW with `fault="NONE"` -- no trust
    penalty. Every complaint nothing could route therefore reached a person,
    repeatably and for free, against section 7's "exactly one route to a human".

    It is now declined before a photograph is taken, which means before a
    complaint record exists. Asserted here because the cheap mistake for a
    later reader is to "fix" this back into an escalation.

    With GROQ_API_KEY cleared (see conftest) `fallback_routing` keeps the
    selected category, so OTHER stays OTHER -- which is also the real
    Groq-unavailable path, not merely a test convenience.
    """
    from backend.models.entities import Complaint, FraudEvent

    order = fresh_delivered_order()
    headers = login(client, *CUSTOMER)

    conversation_id = client.post(
        "/api/customer/chat/start", headers=headers, json={"order_id": order["id"]}
    ).json()["conversation_id"]
    client.post(f"/api/customer/chat/{conversation_id}/reply", headers=headers,
                json={"category": "OTHER"})

    # One clarification is offered, because a description the orchestrator
    # cannot place is usually just brief.
    asked = client.post(f"/api/customer/chat/{conversation_id}/reply", headers=headers,
                        json={"text": "my delivery took over an hour to arrive"})
    assert asked.json()["step"] == "AWAITING_FOLLOWUP"

    # Delivering the order already wrote a CLEAN_ORDER row per party, so the
    # question is whether the decline adds anything -- not whether the ledger
    # is empty.
    events_before = db_session.query(FraudEvent).filter(
        FraudEvent.order_id == order["id"]
    ).count()

    # Still nothing we can check, so the conversation ends politely.
    declined = client.post(f"/api/customer/chat/{conversation_id}/reply", headers=headers,
                           json={"text": "it was just very late, the food was fine"})
    body = declined.json()
    assert body["status"] == "COMPLETED"
    assert body["step"] == "CLOSED"

    closing = body["messages"][-1]
    assert closing["message_type"] == "CLOSURE"
    assert closing["payload"]["closure_reason"] == "OUT_OF_SCOPE"
    # Never a human, and never a promise of one.
    assert "review" not in closing["content"].lower()

    # No complaint record, so nothing to appeal and nothing in the refund
    # arithmetic -- the same shape as the quality gate in section 13.
    assert db_session.query(Complaint).filter(
        Complaint.order_id == order["id"]
    ).count() == 0

    # And the decline wrote no ledger row of its own: asking about a late
    # delivery is not misconduct, so it must not cost the customer anything.
    assert db_session.query(FraudEvent).filter(
        FraudEvent.order_id == order["id"]
    ).count() == events_before

    # The order is untouched, so a customer who described a real problem badly
    # can start again immediately.
    assert client.post(
        "/api/customer/chat/start", headers=headers, json={"order_id": order["id"]}
    ).status_code == 200


def test_detail_can_be_added_while_the_camera_is_open(client, fresh_delivered_order):
    """§7 says a retry may correct its description; now a step exists for it.

    `process_retry_photo` has always applied a corrected description, but a
    retry jumps straight to AWAITING_PHOTO, so there was no point at which the
    customer could supply one. Text at the camera step appends to the
    description and deliberately leaves the step where it is.
    """
    order_id = fresh_delivered_order()["id"]
    headers = login(client, *CUSTOMER)

    conversation_id = client.post(
        "/api/customer/chat/start", headers=headers, json={"order_id": order_id}
    ).json()["conversation_id"]
    client.post(f"/api/customer/chat/{conversation_id}/reply", headers=headers,
                json={"category": "FOOD_SPILLAGE"})
    at_camera = client.post(f"/api/customer/chat/{conversation_id}/reply", headers=headers,
                            json={"text": "the curry leaked"})
    assert at_camera.json()["step"] == "AWAITING_PHOTO"

    added = client.post(f"/api/customer/chat/{conversation_id}/reply", headers=headers,
                        json={"text": "it soaked the rice container too"})
    assert added.status_code == 200, added.text
    # The camera is still what it is waiting for.
    assert added.json()["step"] == "AWAITING_PHOTO"
    transcript = " ".join(m["content"] for m in added.json()["messages"])
    assert "soaked the rice container" in transcript


def test_a_photo_without_a_token_is_refused(client, fresh_delivered_order):
    order_id = fresh_delivered_order()["id"]
    headers = login(client, *CUSTOMER)
    conversation_id = client.post(
        "/api/customer/chat/start", headers=headers, json={"order_id": order_id}
    ).json()["conversation_id"]

    for body in ({"category": "FOOD_SPILLAGE"}, {}, {"text": "it spilled"}):
        client.post(f"/api/customer/chat/{conversation_id}/reply", headers=headers, json=body)

    response = client.post(
        f"/api/customer/chat/{conversation_id}/photo",
        headers=headers,
        files={"photo": ("c.jpg", photo_bytes(), "image/jpeg")},
        data={"capture_token": "forged-token", "capture_source": "CAMERA"},
    )
    # The window is enforced by the server, not by the browser countdown.
    assert response.status_code == 410


def test_another_customer_cannot_open_someone_elses_conversation(client, fresh_delivered_order):
    order_id = fresh_delivered_order()["id"]
    owner = login(client, *CUSTOMER)
    conversation_id = client.post(
        "/api/customer/chat/start", headers=owner, json={"order_id": order_id}
    ).json()["conversation_id"]

    intruder = login(client, "customer2@foodguard.local", "CustomerTwoPass!2026")
    assert client.get(f"/api/customer/chat/{conversation_id}", headers=intruder).status_code == 404
