"""Precomputed DINOv2 features for package photographs.

The tamper check compares three photographs in two passes (dispatch vs
delivery, delivery vs complaint), which is four image encodings through
ViT-B/14 at 448px. On a CPU that is tens of seconds with the customer watching
a spinner.

But the dispatch and delivery photographs exist hours before any complaint, and
nobody is waiting on those requests. So their features are computed at upload
and written beside the photo, leaving the complaint path with a single
encoding.

Two rules this module exists to enforce:

* Features are produced by `package_verifier`, never by a local copy of the
  preprocessing. The fitted threshold in hybrid_config.json is only valid for
  the exact pipeline it was fitted on; a second implementation that drifts by a
  resize or a normalisation silently invalidates every decision.
* Tensors never go in the database. At 448px this is ~1024 x 768 floats, about
  1.5 MB per image even in float16. They are `.pt` files next to the photo,
  with only the path recorded.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Optional, Tuple

import torch
from PIL import Image

from backend.services import storage_service

logger = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parents[2]
SIAMESE_DIR = ROOT_DIR / "backend" / "siamese"

_model = None


def _verifier():
    """The package_verifier module, imported lazily.

    It lives in backend/siamese/, which is not a package, so it is reached by
    path rather than by import. Done lazily because importing it pulls in torch
    and torchvision.
    """
    if str(SIAMESE_DIR) not in sys.path:
        sys.path.insert(0, str(SIAMESE_DIR))
    import package_verifier  # noqa: E402
    return package_verifier


def get_model():
    """The DINOv2 backbone, loaded once per process."""
    global _model
    if _model is None:
        _model = _verifier().load_model()
    return _model


def compute(image: Image.Image) -> Tuple[torch.Tensor, torch.Tensor]:
    """(cls_embedding, patch_embeddings) for one image, on the CPU."""
    return _verifier().extract_features(get_model(), image)


def save(relative_image_path: str, cls_embedding: torch.Tensor, patch_embeddings: torch.Tensor) -> str:
    """Write features beside the photo in float16. Returns the relative path."""
    target = storage_service.embedding_path_for(relative_image_path)
    full = storage_service.resolve(target)
    full.parent.mkdir(parents=True, exist_ok=True)

    torch.save(
        {
            "cls": cls_embedding.to(torch.float16),
            "patches": patch_embeddings.to(torch.float16),
            "model": _verifier().MODEL_NAME,
            "image_size": _verifier().IMAGE_SIZE,
        },
        full,
    )
    return target


def load(relative_embedding_path: str) -> Optional[Tuple[torch.Tensor, torch.Tensor]]:
    """Read cached features back as float32, or None if unusable."""
    if not relative_embedding_path or not storage_service.exists(relative_embedding_path):
        return None

    try:
        blob = torch.load(
            storage_service.resolve(relative_embedding_path),
            map_location="cpu",
            weights_only=True,
        )
    except Exception as exc:  # noqa: BLE001 - a bad cache must never be fatal
        logger.warning("Could not read embedding %s: %s", relative_embedding_path, exc)
        return None

    verifier = _verifier()
    if blob.get("model") != verifier.MODEL_NAME or blob.get("image_size") != verifier.IMAGE_SIZE:
        # Fitted on a different backbone or resolution: recompute rather than
        # compare features that are not commensurable.
        logger.warning(
            "Embedding %s was produced by %s@%s, expected %s@%s -- ignoring cache.",
            relative_embedding_path, blob.get("model"), blob.get("image_size"),
            verifier.MODEL_NAME, verifier.IMAGE_SIZE,
        )
        return None

    return blob["cls"].float(), blob["patches"].float()


def precompute_for_evidence(evidence) -> Optional[str]:
    """Compute and store features for a freshly uploaded photo.

    Best effort: a failure here must never fail the upload. The complaint path
    recomputes on demand if the cache is missing.
    """
    try:
        image_path = storage_service.resolve(evidence.storage_path)
        with Image.open(image_path) as image:
            cls_embedding, patch_embeddings = compute(image.convert("RGB"))
        path = save(evidence.storage_path, cls_embedding, patch_embeddings)
        evidence.embedding_path = path
        return path
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Could not precompute features for %s: %s", evidence.storage_path, exc
        )
        return None


def features_for_evidence(evidence) -> Tuple[torch.Tensor, torch.Tensor]:
    """Cached features for an evidence row, computing them if absent."""
    cached = load(getattr(evidence, "embedding_path", None) or "")
    if cached is not None:
        return cached

    image_path = storage_service.resolve(evidence.storage_path)
    with Image.open(image_path) as image:
        return compute(image.convert("RGB"))
