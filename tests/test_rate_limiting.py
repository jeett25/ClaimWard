"""Rate limiting, verified by turning it on for this module only.

The rest of the suite runs with limits disabled (conftest sets
FOODGUARD_RATELIMIT_ENABLED=false) because it logs in dozens of times from one
address. That leaves the limiter untested, which is how a security control ends
up switched off in production without anybody noticing -- so this module enables
it explicitly and asserts the behaviour.
"""
from fastapi.testclient import TestClient

import pytest

from backend.core.ratelimit import limiter, LOGIN_LIMIT
from backend.main import app
from tests.conftest import CUSTOMER, login


@pytest.fixture
def limited_client():
    """A client with limits on, and the limiter's counters reset afterwards.

    The in-memory store is process-wide and shared with every other test in
    the session, so leaving either the enabled flag or the accumulated hits
    behind would make unrelated tests fail depending on ordering.
    """
    limiter.enabled = True
    limiter.reset()
    try:
        yield TestClient(app)
    finally:
        limiter.reset()
        limiter.enabled = False


def test_repeated_failed_logins_are_eventually_refused(limited_client):
    """The limit is on the endpoint, not on success.

    Argon2id verification is deliberately expensive, so an unthrottled login is
    a CPU-exhaustion vector as well as a credential-stuffing one: the limit has
    to apply to wrong passwords, which is exactly what an attacker sends.
    """
    allowed = int(LOGIN_LIMIT.split("/")[0])

    statuses = [
        limited_client.post(
            "/api/auth/login",
            json={"email": CUSTOMER[0], "password": "definitely-not-the-password"},
        ).status_code
        for _ in range(allowed + 1)
    ]

    assert statuses[:allowed] == [401] * allowed, statuses
    assert statuses[allowed] == 429, (
        f"attempt {allowed + 1} should have been refused, got {statuses}"
    )


def test_the_limit_returns_429_and_not_500(limited_client):
    """A tripped limit must be a 429.

    Without the RateLimitExceeded handler registered in main.py, slowapi's
    exception escapes as an unhandled 500 -- which reads as a broken server
    rather than a throttled client, and would have a real user retrying.
    """
    for _ in range(int(LOGIN_LIMIT.split("/")[0])):
        limited_client.post(
            "/api/auth/login", json={"email": CUSTOMER[0], "password": "wrong"}
        )

    refused = limited_client.post(
        "/api/auth/login", json={"email": CUSTOMER[0], "password": "wrong"}
    )
    assert refused.status_code == 429
    assert "retry-after" in {k.lower() for k in refused.headers}


def test_a_correct_password_still_works_within_the_limit(limited_client):
    """The limit must not break normal use."""
    response = limited_client.post(
        "/api/auth/login", json={"email": CUSTOMER[0], "password": CUSTOMER[1]}
    )
    assert response.status_code == 200, response.text
    assert "access_token" in response.json()


def test_the_chat_reply_works_with_limits_on(limited_client, fresh_delivered_order):
    """Every limited endpoint must take a `response`, not just the login.

    This module previously exercised only `/auth/login`, which happens to
    declare `response: Response` because it sets the session cookie -- so the
    limiter could append its X-RateLimit-* headers and the tests passed.

    `/customer/chat/{id}/reply` did not declare one. With headers_enabled the
    limiter appends headers to *every* call, and raises "parameter `response`
    must be an instance of starlette.responses.Response" when the endpoint has
    none. So that endpoint returned 500 on every request whenever limits were
    on -- which is any real server, since FOODGUARD_RATELIMIT_ENABLED defaults
    to true. The whole suite missed it because conftest switches limits off,
    and this module only ever called the one endpoint that worked.

    Asserting the headers, not just the status, is the point: a 200 alone would
    also pass if somebody "fixed" this by turning headers_enabled off, which
    would leave a throttled client with no idea when to retry.
    """
    order_id = fresh_delivered_order()["id"]
    headers = login(limited_client, *CUSTOMER)

    started = limited_client.post(
        "/api/customer/chat/start", headers=headers, json={"order_id": order_id}
    )
    assert started.status_code == 200, started.text

    replied = limited_client.post(
        f"/api/customer/chat/{started.json()['conversation_id']}/reply",
        headers=headers,
        json={"category": "FOOD_SPILLAGE"},
    )
    assert replied.status_code == 200, replied.text
    assert replied.json()["step"] == "AWAITING_ITEM"

    present = {k.lower() for k in replied.headers}
    assert "x-ratelimit-limit" in present, sorted(present)
    assert "x-ratelimit-remaining" in present, sorted(present)
