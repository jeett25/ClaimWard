"""Evidence storage: where a photo lives, and how it is addressed.

Two jobs:

1. **Naming.** Evidence used to land in one flat directory under a random UUID
   filename, so nothing in the filesystem told you which order a photo belonged
   to. Files are now grouped per order and prefixed by the stage they came
   from, giving a readable chain:

       storage/evidence/ORD-20261120-AB12/
           01_dispatch_20261120T143052Z_a3f5e9.jpg
           02_delivery_20261120T151120Z_7c2d41.jpg
           03_complaint_CMP-20261120-6A90_try1_b81e03.jpg

   The timestamp and the short hash keep names unique across retries within the
   same second, and keep them from being trivially guessable. Access is still
   authorised per request by the storage router -- the filename is never the
   security boundary.

2. **Indirection.** Everything goes through a backend object rather than
   touching Path directly, so local disk can be swapped for S3/R2/Supabase
   Storage later without hunting through call sites. This matters for hosting:
   a container filesystem is ephemeral and would lose every photo on redeploy.

Paths handed around the application are always *relative* POSIX strings
("evidence/ORD-.../01_dispatch_....jpg"). Only the backend resolves them to
somewhere real.
"""
from __future__ import annotations

import hashlib
import re
from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path
from typing import Optional

from backend.core.config import settings
from backend.models.enums import EvidenceType

EVIDENCE_ROOT = "evidence"

# Stage prefixes, ordered so a directory listing reads in chain order.
STAGE_PREFIXES = {
    EvidenceType.RESTAURANT_DISPATCH.value: "01_dispatch",
    EvidenceType.DELIVERY_COMPLETION.value: "02_delivery",
    EvidenceType.CUSTOMER_COMPLAINT.value: "03_complaint",
}

_SAFE_SEGMENT = re.compile(r"[^A-Za-z0-9._-]")


def _safe_segment(value: str, fallback: str = "unknown") -> str:
    """Reduce a value to something safe to use as a single path segment."""
    cleaned = _SAFE_SEGMENT.sub("-", (value or "").strip())
    cleaned = cleaned.strip("-.") or fallback
    return cleaned[:80]


# ---------------------------------------------------------------------------
# Backends
# ---------------------------------------------------------------------------

class StorageBackend(ABC):
    @abstractmethod
    def save_bytes(self, relative_path: str, data: bytes) -> int:
        """Write bytes and return the stored size."""

    @abstractmethod
    def resolve(self, relative_path: str) -> Path:
        """Local filesystem path, for handing to PIL/torch/FileResponse."""

    @abstractmethod
    def exists(self, relative_path: str) -> bool:
        ...

    @abstractmethod
    def delete(self, relative_path: str) -> None:
        ...


class LocalStorageBackend(StorageBackend):
    """Files under the project's storage/ directory."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def _full(self, relative_path: str) -> Path:
        # Reject traversal: the result must stay inside root.
        candidate = (self.root / relative_path).resolve()
        root = self.root.resolve()
        if root not in candidate.parents and candidate != root:
            raise ValueError(f"Refusing path outside storage root: {relative_path}")
        return candidate

    def save_bytes(self, relative_path: str, data: bytes) -> int:
        target = self._full(relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target.stat().st_size

    def resolve(self, relative_path: str) -> Path:
        return self._full(relative_path)

    def exists(self, relative_path: str) -> bool:
        try:
            return self._full(relative_path).exists()
        except ValueError:
            return False

    def delete(self, relative_path: str) -> None:
        try:
            self._full(relative_path).unlink(missing_ok=True)
        except ValueError:
            pass


backend: StorageBackend = LocalStorageBackend(settings.STORAGE_DIR)


# ---------------------------------------------------------------------------
# Naming
# ---------------------------------------------------------------------------

def order_evidence_dir(order_number: str) -> str:
    """Relative directory holding every photo for one order."""
    return f"{EVIDENCE_ROOT}/{_safe_segment(order_number, 'unassigned-order')}"


def build_evidence_filename(
    evidence_type: str,
    sha256_hash: str,
    extension: str,
    complaint_number: Optional[str] = None,
    attempt_number: int = 1,
    captured_at: Optional[datetime] = None,
) -> str:
    """Stage-prefixed, timestamped, collision-resistant filename."""
    prefix = STAGE_PREFIXES.get(evidence_type, "99_other")
    stamp = (captured_at or datetime.utcnow()).strftime("%Y%m%dT%H%M%SZ")
    short_hash = (sha256_hash or "")[:6] or "000000"

    if evidence_type == EvidenceType.CUSTOMER_COMPLAINT.value:
        ref = _safe_segment(complaint_number or "draft", "draft")
        return f"{prefix}_{ref}_try{attempt_number}_{short_hash}{extension}"

    return f"{prefix}_{stamp}_{short_hash}{extension}"


def build_evidence_path(
    order_number: str,
    evidence_type: str,
    sha256_hash: str,
    extension: str,
    complaint_number: Optional[str] = None,
    attempt_number: int = 1,
    captured_at: Optional[datetime] = None,
) -> tuple[str, str]:
    """Return (relative_path, filename) for a new evidence photo."""
    filename = build_evidence_filename(
        evidence_type=evidence_type,
        sha256_hash=sha256_hash,
        extension=extension,
        complaint_number=complaint_number,
        attempt_number=attempt_number,
        captured_at=captured_at,
    )
    return f"{order_evidence_dir(order_number)}/{filename}", filename


def embedding_path_for(relative_image_path: str) -> str:
    """Where the precomputed DINOv2 tensor for a photo lives.

    Beside the photo, same stem, .pt extension. Embeddings are never stored in
    the database: at 448px ViT-B/14 produces roughly 1024 x 768 floats, about
    1.5 MB per image even in float16.
    """
    path = Path(relative_image_path)
    return str(path.with_suffix(".pt")).replace("\\", "/")


# ---------------------------------------------------------------------------
# Convenience
# ---------------------------------------------------------------------------

def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def save(relative_path: str, data: bytes) -> int:
    return backend.save_bytes(relative_path, data)


def resolve(relative_path: str) -> Path:
    return backend.resolve(relative_path)


def exists(relative_path: str) -> bool:
    return backend.exists(relative_path)


def public_url(relative_path: str) -> str:
    """URL the frontend uses to fetch a stored file (authorised per request)."""
    return f"{settings.API_V1_STR}/storage/{relative_path}"
