from pydantic import BaseModel
from typing import Optional
from datetime import datetime

class LoginRequest(BaseModel):
    email: str
    password: str

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    user_id: str
    email: str
    full_name: str
    redirect_url: str

class UserOut(BaseModel):
    id: str
    email: str
    role: str
    full_name: str
    phone: Optional[str] = None
    is_active: bool
    created_at: datetime

    class Config:
        from_attributes = True

class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


class DemoLoginRequest(BaseModel):
    """A role, never an address.

    The caller cannot name the account it wants. That is the whole security
    property of the demo entry point: the set of accounts it can reach is
    fixed in configuration, so it can never become a way into someone else's.
    """

    role: str
