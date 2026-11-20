"""Validation, normalisation and persistence of evidence photographs.

Every image entering the system goes through prepare_image(): it is decoded
(which rejects anything that is not really an image), rotated upright from its
EXIF orientation flag, stripped of metadata by being re-encoded, and hashed.

Two details worth keeping straight:

* The SHA-256 is taken over the **original uploaded bytes**, before
  re-encoding. That is what makes duplicate detection work -- the same file
  submitted twice produces the same fingerprint regardless of what we do to it
  afterwards.
* The bytes written to disk are the **re-encoded** ones, so no EXIF (and no GPS
  coordinates) from the customer's phone is ever persisted.

Storage layout and naming live in storage_service; this module decides what is
acceptable and what gets recorded.
"""
from __future__ import annotations

import hashlib
import io
from typing import Optional, Tuple

from fastapi import HTTPException, status
from PIL import Image, ImageOps
from sqlalchemy.orm import Session

from backend.core.config import settings
from backend.models.entities import ComplaintEvidence, Order, OrderEvidence, User
from backend.models.enums import CaptureSource, EvidenceType
from backend.services import storage_service

_FORMAT_EXTENSIONS = {
    "jpeg": ".jpg",
    "jpg": ".jpg",
    "png": ".png",
    "webp": ".webp",
}


def prepare_image(file_bytes: bytes, original_filename: str = "") -> Tuple[bytes, str, str, str]:
    """Validate and normalise an upload.

    Returns (normalised_bytes, extension, mime_type, sha256_of_original).
    Raises HTTPException for anything unusable.
    """
    if not file_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Empty image file.",
        )

    if len(file_bytes) > settings.MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=(
                "File exceeds maximum allowed size of "
                f"{settings.MAX_FILE_SIZE_BYTES / (1024 * 1024):.0f}MB"
            ),
        )

    # Fingerprint the original bytes -- see module docstring.
    sha256 = hashlib.sha256(file_bytes).hexdigest()

    try:
        img = Image.open(io.BytesIO(file_bytes))
        img_format = (img.format or "jpeg").lower()
        img = ImageOps.exif_transpose(img)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - any decode failure is a bad upload
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid or corrupted image file: {exc}",
        )

    if img_format not in _FORMAT_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported image format. Allowed: JPEG, PNG, WEBP.",
        )

    extension = _FORMAT_EXTENSIONS[img_format]
    mime = "image/jpeg" if extension == ".jpg" else f"image/{extension.lstrip('.')}"

    # Re-encode: this is what strips EXIF rather than merely ignoring it.
    buffer = io.BytesIO()
    if extension == ".png":
        img.save(buffer, format="PNG", optimize=True)
    elif extension == ".webp":
        img.save(buffer, format="WEBP", quality=90)
    else:
        img.convert("RGB").save(buffer, format="JPEG", quality=92, optimize=True)

    return buffer.getvalue(), extension, mime, sha256


def store_evidence_image(
    file_bytes: bytes,
    original_filename: str,
    order_number: str,
    evidence_type: EvidenceType,
    complaint_number: Optional[str] = None,
    attempt_number: int = 1,
) -> Tuple[str, str, str, int, str]:
    """Validate, normalise and write one evidence photo.

    Returns (relative_path, filename, mime_type, stored_size, sha256).
    """
    normalised, extension, mime, sha256 = prepare_image(file_bytes, original_filename)

    relative_path, filename = storage_service.build_evidence_path(
        order_number=order_number,
        evidence_type=evidence_type.value,
        sha256_hash=sha256,
        extension=extension,
        complaint_number=complaint_number,
        attempt_number=attempt_number,
    )

    stored_size = storage_service.save(relative_path, normalised)
    return relative_path, filename, mime, stored_size, sha256


def resolve_capture_source(db: Session, claimed: Optional[str]) -> CaptureSource:
    """Validate the capture source a client claims.

    When dev upload is disabled, a request that admits to being a file upload
    is refused outright. Note the limit of this check: a client that lies and
    claims CAMERA is not caught here. That is what the capture token is for --
    this toggle controls what the product offers, not what an attacker can do.
    """
    from backend.services import settings_service

    if claimed == CaptureSource.DEV_UPLOAD.value:
        if not settings_service.get_bool(
            db, settings_service.DEV_UPLOAD_ENABLED, default=False
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Uploading a photograph from this device is disabled. "
                    "Evidence must be captured with the live camera."
                ),
            )
        return CaptureSource.DEV_UPLOAD

    return CaptureSource.CAMERA


def assess_or_reject(db: Session, file_bytes: bytes, stage_hint: str) -> dict:
    """Refuse an unusable evidence photograph before it is stored.

    This runs at every capture point, not just on complaints. The dispatch
    photograph is the baseline the whole tamper chain is scored against: if it
    is blurry, every later comparison is unreliable in both directions, because
    blur against sharp reads as "changed" even when nothing happened.

    It also closes a fraud vector. A restaurant that always photographs a
    useless blur could never be caught tampering, and a courier with a
    deliberately bad doorstep photo would escape attribution.
    """
    from backend.services import image_quality

    try:
        with Image.open(io.BytesIO(file_bytes)) as image:
            report = image_quality.assess(image.convert("RGB"), db)
    except HTTPException:
        raise
    except Exception:
        # Decoding problems are reported by prepare_image with a better message.
        return {}

    if not report.passed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{report.primary_message} {stage_hint}",
        )

    return report.to_dict()


def record_order_evidence(
    db: Session,
    order: Order,
    user: User,
    evidence_type: EvidenceType,
    file_bytes: bytes,
    original_filename: str,
    capture_source: CaptureSource = CaptureSource.CAMERA,
    device_metadata: Optional[dict] = None,
    commit: bool = True,
) -> OrderEvidence:
    """Store a dispatch or delivery photograph and record it."""
    stage_hint = (
        "This photo is the reference the order is checked against if the "
        "customer reports a problem later, so it has to be clear."
        if evidence_type == EvidenceType.RESTAURANT_DISPATCH
        else "This photo is the proof of how the package arrived, so it has to "
             "be clear."
    )
    quality_report = assess_or_reject(db, file_bytes, stage_hint)

    relative_path, filename, mime, size, sha256 = store_evidence_image(
        file_bytes=file_bytes,
        original_filename=original_filename,
        order_number=order.order_number,
        evidence_type=evidence_type,
    )

    evidence = OrderEvidence(
        order_id=order.id,
        actor_id=user.id,
        actor_role=user.role,
        evidence_type=evidence_type.value,
        storage_path=relative_path,
        file_name=filename,
        mime_type=mime,
        file_size=size,
        sha256_hash=sha256,
        capture_source=capture_source.value,
        device_metadata=device_metadata,
        quality_report=quality_report or None,
    )
    db.add(evidence)

    # Dispatch and delivery photographs are the tamper baseline, and they exist
    # hours before any complaint. Encoding them now means the complaint path
    # does one encoding instead of four. Best effort: never fail the upload.
    from backend.services import embedding_service
    embedding_service.precompute_for_evidence(evidence)

    if commit:
        db.commit()
        db.refresh(evidence)
    else:
        db.flush()

    return evidence


def record_complaint_evidence(
    db: Session,
    complaint,
    order: Order,
    file_bytes: bytes,
    original_filename: str,
    attempt_number: int = 1,
    capture_source: CaptureSource = CaptureSource.CAMERA,
    quality_report: Optional[dict] = None,
    commit: bool = False,
) -> ComplaintEvidence:
    """Store a customer complaint photograph and record it.

    Does not commit by default: the complaint pipeline owns that transaction.
    """
    relative_path, filename, mime, size, sha256 = store_evidence_image(
        file_bytes=file_bytes,
        original_filename=original_filename,
        order_number=order.order_number,
        evidence_type=EvidenceType.CUSTOMER_COMPLAINT,
        complaint_number=getattr(complaint, "complaint_number", None),
        attempt_number=attempt_number,
    )

    evidence = ComplaintEvidence(
        complaint_id=complaint.id,
        storage_path=relative_path,
        file_name=filename,
        mime_type=mime,
        file_size=size,
        sha256_hash=sha256,
        capture_source=capture_source.value,
        attempt_number=attempt_number,
        quality_report=quality_report,
    )
    db.add(evidence)

    if commit:
        db.commit()
        db.refresh(evidence)
    else:
        db.flush()

    return evidence


def find_duplicate_complaint_evidence(
    db: Session,
    sha256_hash: str,
    exclude_complaint_id: Optional[str] = None,
) -> Optional[ComplaintEvidence]:
    """Has this exact image been submitted as complaint evidence before?

    Scoped to complaint evidence only. Dispatch and delivery photos are
    excluded deliberately: restaurant-side photo reuse is a real fraud vector
    but a separate one, and including it would flag every seeded demo order,
    which reuses the same sample images.

    Two files share a SHA-256 only if they are byte-for-byte identical, so a
    hit here is not a heuristic -- it is the same file.
    """
    query = db.query(ComplaintEvidence).filter(
        ComplaintEvidence.sha256_hash == sha256_hash
    )
    if exclude_complaint_id:
        query = query.filter(ComplaintEvidence.complaint_id != exclude_complaint_id)
    return query.order_by(ComplaintEvidence.created_at.asc()).first()
