"""Server-side enforcement of the photo capture window.

Camera-only capture is a browser rule, not a server rule. Without this, anyone
can POST an arbitrary file to the complaint endpoint with their session cookie,
and the thirty-second countdown is just a JavaScript timer they can ignore.

A token is issued when the camera opens, bound to one conversation and one
attempt, valid for the configured window, and usable exactly once. The server
checks the clock, not the client.

Only the hash of the token is stored, so a database read cannot be replayed as
a valid capture.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from backend.models.entities import CaptureToken, ComplaintConversation
from backend.services import settings_service


class CaptureTokenError(Exception):
    """Why a capture was refused, in words the customer can be shown."""


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue(
    db: Session, conversation: ComplaintConversation, attempt_number: int, commit: bool = True
) -> Tuple[str, int, datetime]:
    """Mint a single-use token. Returns (token, window_seconds, expires_at)."""
    window = settings_service.get_int(db, settings_service.CAPTURE_WINDOW_SECONDS, 30)
    token = secrets.token_urlsafe(32)
    expires_at = datetime.utcnow() + timedelta(seconds=window)

    db.add(CaptureToken(
        conversation_id=conversation.id,
        token_hash=_hash(token),
        attempt_number=attempt_number,
        expires_at=expires_at,
    ))

    if commit:
        db.commit()
    else:
        db.flush()

    return token, window, expires_at


def consume(
    db: Session, conversation: ComplaintConversation, token: Optional[str]
) -> CaptureToken:
    """Validate and burn a token, or raise CaptureTokenError.

    Expiry is judged by the server clock. A client that stops its own countdown
    gains nothing.
    """
    if not token:
        raise CaptureTokenError(
            "This photo was not taken through the camera, so it cannot be used."
        )

    record = (
        db.query(CaptureToken)
        .filter(
            CaptureToken.token_hash == _hash(token),
            CaptureToken.conversation_id == conversation.id,
        )
        .first()
    )

    if record is None:
        raise CaptureTokenError(
            "This photo was not taken through the camera, so it cannot be used."
        )

    if record.used_at is not None:
        raise CaptureTokenError(
            "This capture has already been submitted. Please start a new photo."
        )

    if datetime.utcnow() > record.expires_at:
        raise CaptureTokenError(
            "The time to take the photo ran out, so this complaint has been closed. "
            "You can raise a new one and take the photo within the time shown."
        )

    record.used_at = datetime.utcnow()
    db.flush()
    return record


def expire_open_tokens(db: Session, conversation: ComplaintConversation) -> None:
    """Burn any outstanding tokens for a conversation that has ended."""
    now = datetime.utcnow()
    for record in conversation.capture_tokens:
        if record.used_at is None:
            record.used_at = now
