from fastapi import APIRouter, Depends, HTTPException, status, Response, Request
from sqlalchemy.orm import Session

from backend.database.session import get_db
from backend.core.security import verify_password, get_password_hash, create_access_token
from backend.core.config import settings
from backend.models.entities import User
from backend.models.enums import UserRole
from backend.schemas.auth import LoginRequest, TokenResponse, UserOut, ChangePasswordRequest
from backend.api.deps import get_current_user
from backend.core.ratelimit import limiter, LOGIN_LIMIT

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

    redirect_url = ROLE_REDIRECT_MAP.get(user.role, "/customer")
    access_token = create_access_token(data={"sub": user.id, "role": user.role, "email": user.email})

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
        redirect_url=redirect_url
    )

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
