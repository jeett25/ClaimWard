"""The admin review queue and the single-read review screen (Phase 2a).

The assertion that matters most here is the last one: a **customer-facing**
response must never carry a trust score. Design doc §8 rule 5 makes scores
admin-visible only, because a visible score is a gameable one — a courier who
knows they sit at 52 against a floor of 50 knows exactly how much room they
have. That guarantee is the easiest thing in the system to break by accident,
since the evidence builder is shared between the admin and the customer, so it
is pinned by a test rather than trusted to review.
"""
import pytest

from tests.conftest import ADMIN, CUSTOMER, login


@pytest.fixture
def admin_headers(client):
    return login(client, *ADMIN)


@pytest.fixture
def customer_headers(client):
    return login(client, *CUSTOMER)


def test_the_queue_is_oldest_first(client, admin_headers):
    """A review queue sorted newest-first starves its oldest items.

    Those are precisely the ones someone has been waiting on, so the ordering
    is part of the feature rather than a detail.
    """
    rows = client.get("/api/admin/escalations", headers=admin_headers)
    assert rows.status_code == 200
    ages = [row["age_hours"] for row in rows.json()]
    assert ages == sorted(ages, reverse=True), (
        f"oldest (largest age) must come first, got {ages}"
    )


def test_the_queue_reports_age_and_not_an_sla(client, admin_headers):
    """Age is reported; what counts as overdue is the caller's business.

    No SLA is enforced anywhere in the code, deliberately: nothing could
    enforce it, and software asserting a promise it cannot keep is worse than
    an honest silence.
    """
    rows = client.get("/api/admin/escalations", headers=admin_headers).json()
    for row in rows:
        assert "age_hours" in row
        assert isinstance(row["age_hours"], (int, float))
        # Distinguishes the two routes in: the customer asked after a confident
        # rejection, or the models could not decide and it arrived on its own.
        assert "customer_requested" in row


def test_the_queue_is_admin_only(client, customer_headers):
    assert client.get("/api/admin/escalations", headers=customer_headers).status_code == 403
    assert client.get("/api/admin/escalations").status_code in (401, 403)


def test_the_review_read_composes_evidence_and_all_three_parties(
    client, admin_headers, sample_complaint
):
    """One read, so a reviewer is never assembling the case from four tabs."""
    review = client.get(
        f"/api/admin/complaints/{sample_complaint['id']}/review", headers=admin_headers
    )
    assert review.status_code == 200, review.text
    body = review.json()

    # Evidence half, from the shared builder.
    assert body["complaint_number"] == sample_complaint["complaint_number"]
    assert "reasoning" in body
    assert "models" in body
    assert body["visual_included"] is True

    # Every attempt, not only the one that produced the verdict.
    assert "attempt_photos" in body
    assert all("attempt_number" in p for p in body["attempt_photos"])

    # Trust half, composed in the admin router.
    assert set(body["parties"]) == {"customer", "restaurant", "delivery_partner"}
    customer = body["parties"]["customer"]
    assert customer is not None
    assert "score" in customer and "fault_rate_per_100" in customer


def test_a_customer_response_never_carries_a_trust_score(
    client, customer_headers, sample_complaint
):
    """Design §8 rule 5, pinned.

    The evidence builder is shared between the admin review and the customer's
    own explanation. Trust is therefore composed in the admin router only, so
    that the shared builder never knows a score exists and no code path --
    present or future -- can leak one to a customer.
    """
    import json

    for path in (
        f"/api/customer/complaints/{sample_complaint['id']}",
        f"/api/customer/complaints/{sample_complaint['id']}/evidence",
    ):
        response = client.get(path, headers=customer_headers)
        assert response.status_code == 200, response.text
        blob = json.dumps(response.json()).lower()
        for leak in ("fraud_score", "trust_score", "fault_rate", "trust_band", "parties"):
            assert leak not in blob, f"{path} leaked '{leak}'"


def test_the_review_read_is_admin_only(client, customer_headers, sample_complaint):
    """And the customer cannot reach the admin composition by guessing its URL."""
    response = client.get(
        f"/api/admin/complaints/{sample_complaint['id']}/review", headers=customer_headers
    )
    assert response.status_code == 403
