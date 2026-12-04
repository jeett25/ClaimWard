"""One-click entry to the demonstration portals.

This endpoint is an authentication bypass on purpose, so most of what is
asserted here is the shape of the hole: that it is exactly the size of the four
named demonstration accounts and cannot be widened by anything the caller
sends.
"""
import pytest

from backend.core.config import settings
from backend.models.entities import User
from backend.models.enums import UserRole
from tests.conftest import ADMIN, CUSTOMER


@pytest.fixture
def demo_on(monkeypatch):
    monkeypatch.setattr(settings, "DEMO_LOGIN_ENABLED", True)


@pytest.fixture
def demo_off(monkeypatch):
    monkeypatch.setattr(settings, "DEMO_LOGIN_ENABLED", False)


# ---------------------------------------------------------------------------
# What it does
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "role,expected_redirect",
    [
        (UserRole.CUSTOMER.value, "/customer"),
        (UserRole.RESTAURANT.value, "/restaurant"),
        (UserRole.DELIVERY_PARTNER.value, "/delivery"),
        (UserRole.ADMIN.value, "/admin"),
    ],
)
def test_each_role_gets_a_session_and_its_own_portal(
    client, database, demo_on, role, expected_redirect
):
    response = client.post("/api/auth/demo-login", json={"role": role})
    assert response.status_code == 200
    body = response.json()
    assert body["role"] == role
    assert body["redirect_url"] == expected_redirect
    # The same HttpOnly session the password login issues, not a second kind.
    assert settings.COOKIE_NAME in response.cookies


def test_the_session_actually_works(client, database, demo_on):
    """A redirect URL is not proof. Use the cookie on a protected endpoint."""
    client.post("/api/auth/demo-login", json={"role": UserRole.ADMIN.value})
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["role"] == UserRole.ADMIN.value


def test_no_password_is_sent_or_returned(client, database, demo_on):
    response = client.post(
        "/api/auth/demo-login", json={"role": UserRole.CUSTOMER.value}
    )
    assert response.status_code == 200
    # Nothing password-shaped comes back, and nothing went out.
    assert "password" not in response.text.lower()


# ---------------------------------------------------------------------------
# What it refuses
# ---------------------------------------------------------------------------

def test_an_email_in_the_body_is_ignored_entirely(client, database, demo_on):
    """The caller names a role, never an account.

    If an address in the body could reach an account, this would be a way into
    anyone's, which is the one thing it must never become.
    """
    response = client.post(
        "/api/auth/demo-login",
        json={"role": UserRole.CUSTOMER.value, "email": ADMIN[0]},
    )
    assert response.status_code == 200
    # It signed in as the seeded CUSTOMER, not the admin that was named.
    assert response.json()["role"] == UserRole.CUSTOMER.value
    assert response.json()["email"] == settings.DEMO_CUSTOMER_EMAIL


def test_an_unknown_role_is_refused(client, database, demo_on):
    response = client.post("/api/auth/demo-login", json={"role": "SUPERUSER"})
    assert response.status_code == 400


def test_it_is_gone_when_switched_off(client, database, demo_off):
    """A deployment holding real data turns this off, and it must then be
    absent rather than merely refusing, so it tells a prober nothing."""
    response = client.post(
        "/api/auth/demo-login", json={"role": UserRole.ADMIN.value}
    )
    assert response.status_code == 404


def test_a_role_pointed_at_the_wrong_account_fails_closed(
    client, database, demo_on, monkeypatch
):
    """If the seed is ever repointed at an account of another role, refuse.

    The alternative is handing out an admin session because a configuration
    line was edited carelessly.
    """
    monkeypatch.setattr(settings, "DEMO_ADMIN_EMAIL", CUSTOMER[0])
    response = client.post(
        "/api/auth/demo-login", json={"role": UserRole.ADMIN.value}
    )
    assert response.status_code == 503


def test_an_unseeded_role_says_so_rather_than_500(
    client, database, demo_on, monkeypatch
):
    monkeypatch.setattr(settings, "DEMO_ADMIN_EMAIL", "nobody@nowhere.local")
    response = client.post(
        "/api/auth/demo-login", json={"role": UserRole.ADMIN.value}
    )
    assert response.status_code == 503
    assert "seeded" in response.json()["detail"]


def test_an_inactive_demo_account_cannot_be_entered(
    client, database, demo_on, db_session
):
    user = (
        db_session.query(User)
        .filter(User.email == settings.DEMO_DELIVERY_EMAIL)
        .first()
    )
    assert user is not None
    user.is_active = False
    db_session.commit()
    try:
        response = client.post(
            "/api/auth/demo-login", json={"role": UserRole.DELIVERY_PARTNER.value}
        )
        assert response.status_code == 503
    finally:
        user.is_active = True
        db_session.commit()
