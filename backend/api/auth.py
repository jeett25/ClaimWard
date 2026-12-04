from fastapi import APIRouter, Depends, HTTPException, status, Response, Request
from typing import Optional

from sqlalchemy.orm import Session

from backend.database.session import get_db
from backend.core.security import verify_password, get_password_hash, create_access_token
from backend.core.config import settings
from backend.models.entities import User
from backend.models.enums import UserRole
from backend.schemas.auth import (
    LoginRequest,
    TokenResponse,
    UserOut,
    ChangePasswordRequest,
    DemoLoginRequest,
)
from backend.api.deps import get_current_user
from backend.core.ratelimit import limiter, LOGIN_LIMIT, DEMO_LOGIN_LIMIT

router = APIRouter(prefix="/auth", tags=["Authentication"])

# The session cookie's attributes, in one place.
#
# A cookie is identified by name + path + domain, and it is cleared only by a
# Set-Cookie whose attributes match the one that created it. `logout` used to
# call `delete_cookie(key=...)` with nothing else, so it emitted a bare
# expiry for path="/" with no samesite -- which some browsers decline to match
# against the original, leaving the user holding a valid session token after
# being told they had logged out. Defining the attributes once means set and
# delete cannot drift apart again.
def _cookie_attrs() -> dict:
    return {
        "httponly": True,
        "samesite": "lax",
        "secure": settings.COOKIE_SECURE,
        "path": "/",
    }


ROLE_REDIRECT_MAP = {
    UserRole.CUSTOMER.value: "/customer",
    UserRole.RESTAURANT.value: "/restaurant",
    UserRole.DELIVERY_PARTNER.value: "/delivery",
    UserRole.ADMIN.value: "/admin"
}


def _issue_session(user: User, response: Response) -> TokenResponse:
    """Mint the session for a user who has already been authenticated.

    Shared by the password login and the demo entry below, so the two cannot
    drift apart. Nothing in here decides WHETHER to admit someone: that is the
    caller's job, and it is the only difference between the two routes.
    """
    access_token = create_access_token(
        data={"sub": user.id, "role": user.role, "email": user.email}
    )
    response.set_cookie(
        key=settings.COOKIE_NAME,
        value=access_token,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        **_cookie_attrs(),
    )
    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        role=user.role,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        redirect_url=ROLE_REDIRECT_MAP.get(user.role, "/customer"),
    )


# Which seeded account each role's button signs in as. Read from settings so a
# deployment can point them at its own seed, and so no address is written twice.
def _demo_email_for(role: str) -> Optional[str]:
    return {
        UserRole.CUSTOMER.value: settings.DEMO_CUSTOMER_EMAIL,
        UserRole.RESTAURANT.value: settings.DEMO_RESTAURANT_EMAIL,
        UserRole.DELIVERY_PARTNER.value: settings.DEMO_DELIVERY_EMAIL,
        UserRole.ADMIN.value: settings.DEMO_ADMIN_EMAIL,
    }.get(role)


@router.post("/demo-login", response_model=TokenResponse)
@limiter.limit(DEMO_LOGIN_LIMIT)
def demo_login(
    request: Request,
    demo_req: DemoLoginRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    """Sign in to a named demonstration account without a password.

    This exists because the project imitates a delivery platform rather than
    being one: there is no sign-up, so without this a first-time visitor can
    read about the system but never see it work.

    It is an authentication bypass, deliberately, and it is written so that
    what it can reach is fixed in configuration rather than chosen by the
    caller. The request body carries a ROLE, never an address: a caller cannot
    name an account, so this cannot become a way into anyone else's.

    `settings.DEMO_LOGIN_ENABLED` turns it off, and a deployment holding real
    data must do so.
    """
    if not settings.DEMO_LOGIN_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Not found.",
        )

    email = _demo_email_for(demo_req.role)
    if not email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unknown role.",
        )

    user = db.query(User).filter(User.email == email.lower().strip()).first()
    if not user or not user.is_active:
        # The seed has not been run, or the account was disabled. Say so
        # plainly: this is a configuration problem, not a credentials one, and
        # there is no secret to protect here.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "The demonstration account for that role is not available. "
                "The database may not have been seeded."
            ),
        )

    # A demonstration account must never be an ordinary one. If the seed is
    # ever changed to point at a real user, fail rather than hand out a
    # session for it.
    if user.role != demo_req.role:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The demonstration account for that role is misconfigured.",
        )

    return _issue_session(user, response)

@router.post("/login", response_model=TokenResponse)
@limiter.limit(LOGIN_LIMIT)
def login(
    request: Request,
    login_req: LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    # `request` is unused here but required: slowapi reads the client address
    # off it, and raises at startup if a limited endpoint does not take one.
    user = db.query(User).filter(User.email == login_req.email.lower().strip()).first()
    if not user or not verify_password(login_req.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password."
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is inactive. Contact support."
        )

    return _issue_session(user, response)

@router.post("/logout")
def logout(response: Response):
    # Same attributes as set_cookie, or the browser may not match this
    # against the cookie it is meant to clear.
    response.delete_cookie(key=settings.COOKIE_NAME, **_cookie_attrs())
    return {"message": "Logged out successfully"}

@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user

@router.post("/change-password")
def change_password(
    req: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if not verify_password(req.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password verification failed."
        )

    if len(req.new_password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be at least 8 characters long."
        )

    current_user.password_hash = get_password_hash(req.new_password)
    db.commit()
    return {"message": "Password updated successfully."}
