"""Score appeals for all three parties (Phase 2c).

The design tension this resolves: §8 rule 5 makes trust scores admin-visible
only, because a visible score is a gameable one — a courier who knows they sit
at 52 against a floor of 50 knows exactly how much room they have. You cannot
appeal a number you are not allowed to see.

So an appeal targets a specific **event or complaint**, never "my score". The
admin sees the score and adjusts it; the appellant never learns it. §8 needs no
amendment, and all three parties get a real route — closing the old gap where
restaurants could contest nothing.

The test that matters most is the last one: no appellant-facing response may
contain a score.
"""
import json
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from backend.models.enums import AppealStatus, FraudEventType, FraudSubjectType
from tests.conftest import ADMIN, CUSTOMER, DELIVERY, RESTAURANT, login


@pytest.fixture
def admin_headers(client):
    return login(client, *ADMIN)


@pytest.fixture(autouse=True)
def clean_appeals(db_session):
    """Appeals are rate-limited per subject, so each test starts clean."""
    from backend.models.entities import ScoreAppeal

    db_session.query(ScoreAppeal).delete()
    db_session.commit()
    yield
    db_session.query(ScoreAppeal).delete()
    db_session.commit()


def _penalty_for(db_session, subject_type, subject_id, delta="-18.00"):
    """A negative ledger row for this subject, as something to appeal."""
    from backend.models.entities import FraudEvent

    event = FraudEvent(
        subject_type=subject_type,
        subject_id=subject_id,
        event_type=FraudEventType.CLAIM_PROVEN_FALSE.value,
        delta=Decimal(delta),
        score_before=Decimal("100.00"),
        score_after=Decimal("82.00"),
        reason="Synthetic penalty for appeal tests.",
    )
    db_session.add(event)
    db_session.commit()
    return event


def _subject_of(db_session, email):
    from backend.models.entities import User
    from backend.services import appeal_service

    user = db_session.query(User).filter(User.email == email).one()
    return user, appeal_service.subject_for_user(db_session, user)


@pytest.mark.parametrize("who", [CUSTOMER, RESTAURANT, DELIVERY])
def test_all_three_parties_can_appeal(client, db_session, who):
    """Including restaurants, which previously had no route to contest at all."""
    user, (subject_type, subject_id) = _subject_of(db_session, who[0])
    assert subject_type is not None, f"{who[0]} should resolve to a trust subject"
    event = _penalty_for(db_session, subject_type, subject_id)

    headers = login(client, *who)
    response = client.post("/api/appeals", headers=headers, json={
        "reason": "This penalty was recorded against us in error, please review.",
        "fraud_event_id": event.id,
    })
    assert response.status_code == 201, response.text
    assert response.json()["status"] == AppealStatus.OPEN.value


def test_an_appeal_must_name_what_it_contests(client, db_session):
    """An appeal against nothing in particular is an appeal against the score.

    Which is exactly what §8 rule 5 forbids, so the requirement is enforced
    rather than left to convention.
    """
    headers = login(client, *CUSTOMER)
    response = client.post("/api/appeals", headers=headers, json={
        "reason": "I am unhappy with my standing on this platform generally.",
    })
    assert response.status_code == 400
    assert "naming" in response.json()["detail"] or "name" in response.json()["detail"]


def test_a_party_cannot_appeal_another_partys_penalty(client, db_session):
    """And the refusal does not confirm the record exists.

    Saying "that is not yours" would leak that it is somebody's.
    """
    _, (courier_type, courier_id) = _subject_of(db_session, DELIVERY[0])
    someone_elses = _penalty_for(db_session, courier_type, courier_id)

    headers = login(client, *CUSTOMER)
    response = client.post("/api/appeals", headers=headers, json={
        "reason": "I would like this particular penalty reviewed please.",
        "fraud_event_id": someone_elses.id,
    })
    assert response.status_code == 400
    assert "could not be found" in response.json()["detail"]


def test_only_one_appeal_may_be_open_at_a_time(client, db_session):
    """If appealing is free it becomes the default path — §7's reasoning."""
    _, (subject_type, subject_id) = _subject_of(db_session, CUSTOMER[0])
    first = _penalty_for(db_session, subject_type, subject_id)
    second = _penalty_for(db_session, subject_type, subject_id)

    headers = login(client, *CUSTOMER)
    assert client.post("/api/appeals", headers=headers, json={
        "reason": "The first of these penalties was wrong, please review it.",
        "fraud_event_id": first.id,
    }).status_code == 201

    blocked = client.post("/api/appeals", headers=headers, json={
        "reason": "And the second one was also wrong, please review that too.",
        "fraud_event_id": second.id,
    })
    assert blocked.status_code == 400
    assert "already have an appeal open" in blocked.json()["detail"]


def test_a_cooldown_follows_a_decided_appeal(client, db_session, admin_headers):
    """Otherwise a rejected appellant simply re-files immediately."""
    from backend.models.entities import ScoreAppeal

    _, (subject_type, subject_id) = _subject_of(db_session, CUSTOMER[0])
    event = _penalty_for(db_session, subject_type, subject_id)
    headers = login(client, *CUSTOMER)

    created = client.post("/api/appeals", headers=headers, json={
        "reason": "Please review this penalty, I believe it was a mistake.",
        "fraud_event_id": event.id,
    }).json()

    decided = client.post(
        f"/api/admin/appeals/{created['id']}/decide", headers=admin_headers,
        json={"uphold": False, "note": "Evidence supports the original decision."},
    )
    assert decided.status_code == 200
    assert decided.json()["status"] == AppealStatus.REJECTED.value

    again = client.post("/api/appeals", headers=headers, json={
        "reason": "I still disagree with the outcome and want another review.",
        "fraud_event_id": event.id,
    })
    assert again.status_code == 400
    assert "day" in again.json()["detail"]


def test_upholding_moves_the_score_through_the_existing_admin_path(
    client, db_session, admin_headers
):
    """§8 rule 4: only the rules engine and an admin adjustment move a score.

    So an upheld appeal must reuse `adjust_manually` and leave a
    MANUAL_ADJUSTMENT row -- no new score-mutation path.
    """
    from backend.models.entities import CustomerProfile, FraudEvent

    _, (subject_type, subject_id) = _subject_of(db_session, CUSTOMER[0])
    event = _penalty_for(db_session, subject_type, subject_id)
    profile = db_session.query(CustomerProfile).filter(
        CustomerProfile.id == subject_id
    ).one()
    profile.fraud_score = Decimal("70.00")
    db_session.commit()

    headers = login(client, *CUSTOMER)
    created = client.post("/api/appeals", headers=headers, json={
        "reason": "The photo was unclear but the dish really was missing.",
        "fraud_event_id": event.id,
    }).json()

    response = client.post(
        f"/api/admin/appeals/{created['id']}/decide", headers=admin_headers,
        json={"uphold": True, "note": "Reviewed the photo; claim stands.", "new_score": 88},
    )
    assert response.status_code == 200
    assert response.json()["status"] == AppealStatus.UPHELD.value

    db_session.refresh(profile)
    assert Decimal(profile.fraud_score) == Decimal("88.00")

    adjustments = db_session.query(FraudEvent).filter(
        FraudEvent.subject_id == subject_id,
        FraudEvent.event_type == FraudEventType.MANUAL_ADJUSTMENT.value,
    ).all()
    assert adjustments, "an upheld appeal must leave a MANUAL_ADJUSTMENT row"


def test_an_upheld_appeal_writes_an_audit_entry(client, db_session, admin_headers):
    from backend.models.entities import AdminAuditLog

    _, (subject_type, subject_id) = _subject_of(db_session, CUSTOMER[0])
    event = _penalty_for(db_session, subject_type, subject_id)
    headers = login(client, *CUSTOMER)
    created = client.post("/api/appeals", headers=headers, json={
        "reason": "Requesting a review of this recorded penalty, please.",
        "fraud_event_id": event.id,
    }).json()

    client.post(
        f"/api/admin/appeals/{created['id']}/decide", headers=admin_headers,
        json={"uphold": True, "note": "Agreed, the complaint was mishandled."},
    )

    logged = db_session.query(AdminAuditLog).filter(
        AdminAuditLog.action == "DECIDE_APPEAL",
        AdminAuditLog.target_id == created["id"],
    ).first()
    assert logged is not None


def test_an_appeal_cannot_be_decided_twice(client, db_session, admin_headers):
    _, (subject_type, subject_id) = _subject_of(db_session, CUSTOMER[0])
    event = _penalty_for(db_session, subject_type, subject_id)
    headers = login(client, *CUSTOMER)
    created = client.post("/api/appeals", headers=headers, json={
        "reason": "Please take another look at this penalty on my account.",
        "fraud_event_id": event.id,
    }).json()

    url = f"/api/admin/appeals/{created['id']}/decide"
    body = {"uphold": False, "note": "Original decision stands on review."}
    assert client.post(url, headers=admin_headers, json=body).status_code == 200
    assert client.post(url, headers=admin_headers, json=body).status_code == 400


def test_an_open_appeal_blocks_a_score_refresh(db_session):
    """Closes the gap left open in commit 4.

    Refreshing a subject whose appeal is being read would move the very number
    the reviewer is weighing.
    """
    from backend.models.entities import CustomerProfile, ScoreAppeal, User
    from backend.services import score_refresh_service

    user, (subject_type, subject_id) = _subject_of(db_session, CUSTOMER[0])
    profile = db_session.query(CustomerProfile).filter(
        CustomerProfile.id == subject_id
    ).one()
    event = _penalty_for(db_session, subject_type, subject_id)

    db_session.add(ScoreAppeal(
        subject_type=subject_type, subject_id=subject_id,
        raised_by_user_id=user.id, fraud_event_id=event.id,
        reason="Open while the refresh runs.", status=AppealStatus.OPEN.value,
    ))
    profile.fraud_score = Decimal("44.00")
    db_session.commit()

    outcome = score_refresh_service.apply_refresh(db_session)
    db_session.refresh(profile)

    assert Decimal(profile.fraud_score) == Decimal("44.00"), (
        "a subject with an open appeal must not be refreshed"
    )
    assert outcome.skipped_open_case >= 1

    profile.fraud_score = Decimal("100.00")
    db_session.commit()


@pytest.mark.parametrize("who", [CUSTOMER, RESTAURANT, DELIVERY])
def test_no_appellant_response_ever_contains_a_score(client, db_session, who):
    """§8 rule 5, pinned for every party and every appellant-facing endpoint.

    A restaurant may see its confirmed-fault count — factual, and the thing it
    would actually dispute — but never the score behind it.
    """
    user, (subject_type, subject_id) = _subject_of(db_session, who[0])
    event = _penalty_for(db_session, subject_type, subject_id)
    headers = login(client, *who)

    client.post("/api/appeals", headers=headers, json={
        "reason": "Contesting this penalty, which I believe was recorded wrongly.",
        "fraud_event_id": event.id,
    })

    for path in ("/api/appeals/eligible", "/api/appeals/mine"):
        response = client.get(path, headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        blob = json.dumps(body).lower()
        for leak in ("fraud_score", "\"score\"", "score_before", "score_after", "band"):
            assert leak not in blob, f"{path} leaked {leak} for {who[0]}"

    # But the factual count a restaurant would actually dispute is present.
    eligible = client.get("/api/appeals/eligible", headers=headers).json()
    assert "confirmed_faults" in eligible
    assert "fault_rate_per_100" in eligible
