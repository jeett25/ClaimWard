import hashlib
import io
import os
import uuid
from pathlib import Path
from typing import Optional, Tuple
from PIL import Image, ImageOps
from fastapi import HTTPException, UploadFile, status
from sqlalchemy.orm import Session
from backend.core.config import settings
from backend.models.entities import OrderEvidence, ComplaintEvidence, User
from backend.models.enums import EvidenceType, UserRole

def sanitize_and_store_image(
    file_bytes: bytes,
    original_filename: str,
    target_subdir: str = "evidence"
) -> Tuple[str, str, str, int, str]:
    """
    Validates file bytes, checks magic header / decodes via PIL,
    transposes EXIF, strips harmful EXIF tags, generates a secure random filename,
    computes SHA-256, and stores inside project storage directory.
    Returns: (stored_rel_path, secure_filename, mime_type, file_size, sha256_hash)
    """
    if len(file_bytes) > settings.MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds maximum allowed size of {settings.MAX_FILE_SIZE_BYTES / (1024*1024):.0f}MB"
        )

    # Validate image decoding
    try:
        img = Image.open(io.BytesIO(file_bytes))
        img = ImageOps.exif_transpose(img)
        img_format = img.format.lower() if img.format else "jpeg"
        if img_format not in ["jpeg", "jpg", "png", "webp"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unsupported image format. Allowed: JPEG, PNG, WEBP."
            )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid or corrupted image file: {str(e)}"
        )

    # Standardize extension and mime
    ext = ".jpg" if img_format in ["jpeg", "jpg"] else f".{img_format}"
    mime = "image/jpeg" if ext == ".jpg" else f"image/{img_format}"

    # Generate SHA-256 hash
    sha256 = hashlib.sha256(file_bytes).hexdigest()

    # Re-save image stripped of raw EXIF metadata into project storage
    secure_filename = f"{uuid.uuid4().hex}_{sha256[:12]}{ext}"
    target_dir = settings.STORAGE_DIR / target_subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / secure_filename

    # Save cleanly
    if ext == ".png":
        img.save(target_path, format="PNG", optimize=True)
    elif ext == ".webp":
        img.save(target_path, format="WEBP", quality=90)
    else:
        img = img.convert("RGB")
        img.save(target_path, format="JPEG", quality=92, optimize=True)

    stored_size = target_path.stat().st_size
    rel_path = f"{target_subdir}/{secure_filename}"

    return rel_path, secure_filename, mime, stored_size, sha256


def record_order_evidence(
    db: Session,
    order_id: str,
    user: User,
    evidence_type: EvidenceType,
    file_bytes: bytes,
    original_filename: str,
    device_metadata: Optional[dict] = None
) -> OrderEvidence:
    """Store order evidence in private storage and persist record in DB."""
    rel_path, secure_filename, mime, size, sha256 = sanitize_and_store_image(
        file_bytes, original_filename, target_subdir="evidence"
    )

    evidence = OrderEvidence(
        order_id=order_id,
        actor_id=user.id,
        actor_role=user.role,
        evidence_type=evidence_type.value,
        storage_path=rel_path,
        file_name=secure_filename,
        mime_type=mime,
        file_size=size,
        sha256_hash=sha256,
        device_metadata=device_metadata
    )
    db.add(evidence)
    db.commit()
    db.refresh(evidence)
    return evidence


def record_complaint_evidence(
    db: Session,
    complaint_id: str,
    file_bytes: bytes,
    original_filename: str
) -> ComplaintEvidence:
    """Store complaint evidence and persist DB record."""
    rel_path, secure_filename, mime, size, sha256 = sanitize_and_store_image(
        file_bytes, original_filename, target_subdir="evidence"
    )

    evidence = ComplaintEvidence(
        complaint_id=complaint_id,
        storage_path=rel_path,
        file_name=secure_filename,
        mime_type=mime,
        file_size=size,
        sha256_hash=sha256
    )
    db.add(evidence)
    db.commit()
    db.refresh(evidence)
    return evidence
