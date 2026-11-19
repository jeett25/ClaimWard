from fastapi import APIRouter, Depends, HTTPException, status, Response, Request
from sqlalchemy.orm import Session

from backend.database.session import get_db
from backend.core.security import verify_password, get_password_hash, create_access_token
from backend.core.config import settings
from backend.models.entities import User
from backend.models.enums import UserRole
from backend.schemas.auth import LoginRequest, TokenResponse, UserOut, ChangePasswordRequest
from backend.api.deps import get_current_user

router = APIRouter(prefix="/auth", tags=["Authentication"])

ROLE_REDIRECT_MAP = {
    UserRole.CUSTOMER.value: "/customer",
    UserRole.RESTAURANT.value: "/restaurant",
    UserRole.DELIVERY_PARTNER.value: "/delivery",
    UserRole.ADMIN.value: "/admin"
}

@router.post("/login", response_model=TokenResponse)
def login(login_req: LoginRequest, response: Response, db: Session = Depends(get_db)):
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

    # Set secure HttpOnly cookie
    response.set_cookie(
        key=settings.COOKIE_NAME,
        value=access_token,
        httponly=True,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        samesite="lax",
        secure=False  # Allow local HTTP testing; in production set to True over HTTPS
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
    response.delete_cookie(key=settings.COOKIE_NAME)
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
