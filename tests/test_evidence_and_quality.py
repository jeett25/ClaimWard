"""Evidence integrity: the quality gate, capture tokens and duplicate detection.

These guard the inputs. Everything downstream -- the tamper chain, the
ingredient check, the trust ledger -- assumes the photographs it is given are
real, readable and fresh.
"""
import io

import pytest
from fastapi import HTTPException
from PIL import Image

from tests.conftest import black_bytes, blurry_bytes, photo_bytes


# ---------------------------------------------------------------------------
# Quality gate
# ---------------------------------------------------------------------------

def test_quality_gate_accepts_a_real_photograph():
    from backend.services import image_quality
    report = image_quality.assess(Image.open(io.BytesIO(photo_bytes())))
    assert report.passed, report.issues


def test_quality_gate_rejects_a_blank_capture():
    """The failure mode the camera bug produced: a frame that never started."""
    from backend.services import image_quality
    report = image_quality.assess(Image.open(io.BytesIO(black_bytes())))
    assert not report.passed
    assert "BLANK_IMAGE" in [i.code for i in report.issues]


def test_quality_gate_rejects_an_image_with_no_detail():
    from backend.services import image_quality
    report = image_quality.assess(Image.open(io.BytesIO(blurry_bytes())))
    assert not report.passed
    assert "TOO_BLURRY" in [i.code for i in report.issues]


def test_quality_gate_rejects_a_tiny_image():
    from backend.services import image_quality
    report = image_quality.assess(Image.open(io.BytesIO(photo_bytes(size=100))))
    assert not report.passed
    assert "TOO_SMALL" in [i.code for i in report.issues]


def test_dispatch_photographs_are_gated_too(db_session):
    """Not just complaints.

    A blurry dispatch photo is the worse case: it is the baseline the whole
    tamper chain is scored against, and it would also let a restaurant make
    itself uncheckable on purpose.
    """
    from backend.services.evidence_service import assess_or_reject

    assert assess_or_reject(db_session, photo_bytes(), "baseline") is not None

    with pytest.raises(HTTPException) as caught:
        assess_or_reject(db_session, black_bytes(), "baseline")
    assert caught.value.status_code == 400
    assert "blank" in caught.value.detail.lower()


# ---------------------------------------------------------------------------
# Duplicate evidence
# ---------------------------------------------------------------------------

def test_identical_files_hash_identically():
    from backend.services.evidence_service import prepare_image

    data = photo_bytes(seed=7)
    _, _, _, first = prepare_image(data, "a.jpg")
    _, _, _, second = prepare_image(data, "renamed.jpg")
    _, _, _, different = prepare_image(photo_bytes(seed=8), "c.jpg")

    assert first == second, "the same bytes must produce the same fingerprint"
    assert first != different


def test_duplicate_lookup_ignores_order_evidence(db_session):
    """Scoped to complaint photos only.

    Restaurant-side reuse is a separate fraud vector, and including it would
    flag every seeded demo order, which reuses the same sample images.
    """
    from backend.models.entities import OrderEvidence
    from backend.services.evidence_service import find_duplicate_complaint_evidence

    existing = db_session.query(OrderEvidence).first()
    if existing is None:
        pytest.skip("no order evidence seeded")
    assert find_duplicate_complaint_evidence(db_session, existing.sha256_hash) is None


# ---------------------------------------------------------------------------
# Capture tokens
# ---------------------------------------------------------------------------

def test_capture_token_is_stored_only_as_a_hash():
    from backend.services import capture_token_service as tokens
    assert tokens._hash("abc") == tokens._hash("abc")
    assert tokens._hash("abc") != tokens._hash("abd")
    assert len(tokens._hash("abc")) == 64


def test_capture_token_rejects_missing_and_unknown_tokens(db_session):
    from backend.models.entities import ComplaintConversation, CustomerProfile, Order
    from backend.services import capture_token_service as tokens

    order = db_session.query(Order).first()
    profile = db_session.query(CustomerProfile).first()
    conversation = ComplaintConversation(order_id=order.id, customer_id=profile.id)
    db_session.add(conversation)
    db_session.flush()

    with pytest.raises(tokens.CaptureTokenError):
        tokens.consume(db_session, conversation, None)

    with pytest.raises(tokens.CaptureTokenError):
        tokens.consume(db_session, conversation, "not-a-real-token")

    db_session.rollback()


def test_capture_token_is_single_use_and_expires(db_session):
    from datetime import datetime, timedelta

    from backend.models.entities import ComplaintConversation, CustomerProfile, Order
    from backend.services import capture_token_service as tokens

    order = db_session.query(Order).first()
    profile = db_session.query(CustomerProfile).first()
    conversation = ComplaintConversation(order_id=order.id, customer_id=profile.id)
    db_session.add(conversation)
    db_session.flush()

    token, window, expires_at = tokens.issue(db_session, conversation, 1, commit=False)
    assert window > 0
    assert expires_at > datetime.utcnow()

    tokens.consume(db_session, conversation, token)          # first use works

    with pytest.raises(tokens.CaptureTokenError) as caught:
        tokens.consume(db_session, conversation, token)      # second does not
    assert "already been submitted" in str(caught.value)

    # An expired token is refused even though it was never used. The server
    # clock decides, so stopping the browser countdown gains nothing.
    second, _, _ = tokens.issue(db_session, conversation, 2, commit=False)
    record = conversation.capture_tokens[-1]
    record.expires_at = datetime.utcnow() - timedelta(seconds=1)
    db_session.flush()

    with pytest.raises(tokens.CaptureTokenError) as caught:
        tokens.consume(db_session, conversation, second)
    assert "ran out" in str(caught.value)

    db_session.rollback()


# ---------------------------------------------------------------------------
# Verdict reasoning
# ---------------------------------------------------------------------------

def test_reasoning_is_always_returned_but_pictures_are_gated(db_session):
    """A customer always learns why; the boxes depend on the setting.

    A decision someone cannot understand is indistinguishable from an arbitrary
    one, so the written reasons are never withheld. The visual evidence is,
    because showing a claimant exactly what the detector keys on tells them
    what to game.
    """
    from backend.models.entities import Complaint
    from backend.services import evidence_report

    complaint = db_session.query(Complaint).first()
    if complaint is None:
        pytest.skip("no complaint available")

    without = evidence_report.build(db_session, complaint, include_visual=False)
    assert "reasoning" in without
    assert without["visual_included"] is False
    assert "annotated_url" not in without
    assert "chain" not in without

    with_visual = evidence_report.build(db_session, complaint, include_visual=True)
    assert with_visual["visual_included"] is True
    assert "chain" in with_visual


def test_a_customer_cannot_read_another_complaint(client, db_session):
    from backend.models.entities import Complaint

    from tests.conftest import CUSTOMER, login

    complaint = db_session.query(Complaint).first()
    if complaint is None:
        pytest.skip("no complaint available")

    intruder = login(client, "customer3@foodguard.local", "CustomerThreePass!2026")
    response = client.get(
        f"/api/customer/complaints/{complaint.id}/evidence", headers=intruder
    )
    assert response.status_code == 404


def test_reasoning_turns_findings_into_sentences():
    """Not jargon: these lines are shown to a customer."""
    from types import SimpleNamespace as NS

    from backend.services import evidence_report

    complaint = NS(
        decisions=[],
        inference_results=[NS(
            status="SUCCESS", model_name="ingredients_detect", error_message=None,
            raw_detections={"findings": [
                {"detector_class": "gulabjamun", "item_name": "Gulab Jamun",
                 "outcome": "SHORTFALL", "expected_count": 8, "detected_count": 6},
                {"detector_class": "spring onion", "item_name": "Hakka Noodles",
                 "outcome": "UNWANTED_PRESENT"},
            ]},
        )],
    )

    lines = evidence_report.reasoning_lines(complaint)
    assert any("8" in line and "6" in line for line in lines)
    assert any("left out" in line for line in lines)


# ---------------------------------------------------------------------------
# Complaint eligibility
# ---------------------------------------------------------------------------

def test_a_refunded_order_cannot_be_complained_about_again(db_session):
    """One order, one refund.

    Checking only for remaining balance is too weak: a 280 rupee item refunded
    from a 310 rupee order leaves the delivery fee behind, which would keep the
    order open to another claim over the postage.
    """
    from decimal import Decimal

    from backend.models.entities import Order
    from backend.services.complaint_service import complaint_eligibility

    order = db_session.query(Order).filter(Order.status == "DELIVERED").first()
    if order is None:
        pytest.skip("no delivered order available")

    original = Decimal(order.refunded_amount)
    try:
        order.refunded_amount = Decimal("0.00")
        db_session.flush()
        allowed, reason = complaint_eligibility(db_session, order)
        assert allowed is True and reason is None

        # A partial refund closes the order too. Refunding a 280 item from a
        # 310 order leaves the delivery fee, which must not reopen it.
        order.refunded_amount = Decimal("280.00")
        db_session.flush()
        allowed, reason = complaint_eligibility(db_session, order)
        assert allowed is False
        assert "already been refunded" in reason

        order.refunded_amount = Decimal(order.refundable_amount)
        db_session.flush()
        allowed, reason = complaint_eligibility(db_session, order)
        assert allowed is False
    finally:
        order.refunded_amount = original
        db_session.rollback()


def test_an_undelivered_order_cannot_be_complained_about(client, db_session, database):
    """Places its own order rather than hoping an undelivered one exists."""
    from backend.models.entities import Order
    from backend.services.complaint_service import complaint_eligibility

    from tests.conftest import CUSTOMER, login

    headers = login(client, *CUSTOMER)
    listing = client.get("/api/customer/restaurants", headers=headers).json()
    detail = client.get(
        f"/api/customer/restaurants/{listing[0]['id']}", headers=headers
    ).json()

    placed = client.post("/api/customer/orders", headers=headers, json={
        "restaurant_id": detail["id"],
        "items": [{"menu_item_id": detail["menu_items"][0]["id"], "quantity": 1}],
        "delivery_address": "Flat 402, Sunshine Heights, Bandra West",
    })
    assert placed.status_code == 200, placed.text
    assert placed.json()["can_complain"] is False

    order = db_session.query(Order).filter(Order.id == placed.json()["id"]).first()
    allowed, reason = complaint_eligibility(db_session, order)
    assert allowed is False
    assert "delivered" in reason


def test_the_chat_refuses_to_start_on_a_fully_refunded_order(client, db_session, delivered_order):
    """Enforced on the server, not only by hiding a button."""
    from decimal import Decimal

    from backend.models.entities import Order

    from tests.conftest import CUSTOMER, login

    session_order = db_session.query(Order).filter(
        Order.id == delivered_order["id"]
    ).first()
    original = Decimal(session_order.refunded_amount)

    try:
        session_order.refunded_amount = Decimal(session_order.refundable_amount)
        db_session.commit()

        headers = login(client, *CUSTOMER)
        response = client.post("/api/customer/chat/start", headers=headers,
                               json={"order_id": delivered_order["id"]})
        assert response.status_code == 400
        assert "already been refunded" in response.json()["detail"]
    finally:
        session_order.refunded_amount = original
        db_session.commit()


def test_an_annotated_image_is_served_through_its_source_photo(client, db_session):
    """A derived file has no database row, so it is authorised via its source.

    Without that mapping the annotated image can only ever 404, and the
    customer's "why was this decided" panel shows a broken image.
    """
    from backend.models.entities import ComplaintEvidence
    from backend.services import annotation_service

    from tests.conftest import ADMIN, login

    evidence = db_session.query(ComplaintEvidence).first()
    if evidence is None:
        pytest.skip("no complaint evidence available")

    annotated = annotation_service.annotated_path_for(evidence.storage_path)
    assert annotation_service.source_path_for(annotated) == evidence.storage_path

    # Render one so there is something to fetch.
    rendered = annotation_service.render(
        evidence.storage_path,
        [{"class": "paneer", "confidence": 0.8, "bbox": [10, 10, 120, 120]}],
    )
    assert rendered == annotated

    headers = login(client, *ADMIN)
    response = client.get(f"/api/storage/{annotated}", headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("image/")


# ---------------------------------------------------------------------------
# Retakes
# ---------------------------------------------------------------------------

def test_a_poor_photo_offers_a_retake_rather_than_closing(client, fresh_delivered_order):
    """A photo that cannot be analysed is a problem with the evidence.

    It is not a verdict on the claim, so the complaint stays open, nothing is
    recorded against the customer, and they are told what to fix.
    """
    from tests.conftest import CUSTOMER, login

    headers = login(client, *CUSTOMER)
    order_id = fresh_delivered_order()["id"]
    conversation_id = client.post(
        "/api/customer/chat/start", headers=headers, json={"order_id": order_id}
    ).json()["conversation_id"]

    for body in ({"category": "FOOD_SPILLAGE"}, {}, {"text": "it leaked"}):
        client.post(f"/api/customer/chat/{conversation_id}/reply", headers=headers, json=body)

    token = client.post(
        f"/api/customer/chat/{conversation_id}/capture-token", headers=headers
    ).json()["capture_token"]

    response = client.post(
        f"/api/customer/chat/{conversation_id}/photo",
        headers=headers,
        files={"photo": ("blurry.jpg", blurry_bytes(), "image/jpeg")},
        data={"capture_token": token, "capture_source": "CAMERA"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ACTIVE", "the complaint must stay open"
    assert body["step"] == "AWAITING_PHOTO", "the camera must be offered again"

    retakes = [m for m in body["messages"] if m["message_type"] == "QUALITY_RETAKE"]
    assert len(retakes) == 1
    assert "blurry" in retakes[0]["content"].lower()
    assert retakes[0]["payload"]["remaining"] >= 1


def test_repeated_poor_photos_eventually_close_the_complaint(client, fresh_delivered_order):
    """Unlimited retakes would let a conversation be stalled forever."""
    from backend.services import settings_service

    from tests.conftest import CUSTOMER, login

    headers = login(client, *CUSTOMER)
    order_id = fresh_delivered_order()["id"]
    conversation_id = client.post(
        "/api/customer/chat/start", headers=headers, json={"order_id": order_id}
    ).json()["conversation_id"]

    for body in ({"category": "FOOD_SPILLAGE"}, {}, {"text": "it leaked"}):
        client.post(f"/api/customer/chat/{conversation_id}/reply", headers=headers, json=body)

    limit = settings_service.DEFAULTS[settings_service.MAX_QUALITY_RETAKES]
    body = None
    for _ in range(limit):
        token = client.post(
            f"/api/customer/chat/{conversation_id}/capture-token", headers=headers
        ).json().get("capture_token")
        if token is None:
            break
        body = client.post(
            f"/api/customer/chat/{conversation_id}/photo",
            headers=headers,
            files={"photo": ("blurry.jpg", blurry_bytes(), "image/jpeg")},
            data={"capture_token": token, "capture_source": "CAMERA"},
        ).json()

    assert body is not None
    assert body["status"] == "CLOSED"
    assert body["messages"][-1]["payload"]["closure_reason"] == "QUALITY_FAILURE"


def test_a_small_photo_is_still_analysable():
    """The detector runs at 768px and upscales, so only thumbnails are unusable."""
    import io as _io

    from PIL import Image as _Image

    from backend.services import image_quality

    from tests.conftest import photo_bytes

    assert image_quality.assess(
        _Image.open(_io.BytesIO(photo_bytes(size=300)))
    ).passed, "a 300px photo must not be refused"

    report = image_quality.assess(_Image.open(_io.BytesIO(photo_bytes(size=120))))
    assert not report.passed
    assert "TOO_SMALL" in [i.code for i in report.issues]


def test_the_direct_endpoint_reports_a_bad_photo_cleanly(client, fresh_delivered_order):
    """An unusable photo is a client error, not a server fault.

    The chat can offer a retake because it has a conversation to return to.
    This endpoint has none, so it must at least say what was wrong rather than
    letting the exception surface as a 500.
    """
    from tests.conftest import CUSTOMER, login

    headers = login(client, *CUSTOMER)
    order_id = fresh_delivered_order()["id"]

    response = client.post(
        "/api/customer/complaints",
        headers=headers,
        data={
            "order_id": order_id,
            "category": "FOOD_SPILLAGE",
            "description": "it leaked",
        },
        files={"photo": ("blurry.jpg", blurry_bytes(), "image/jpeg")},
    )

    assert response.status_code == 422, response.text
    assert "blurry" in response.json()["detail"].lower()
