"""Draws what the model saw onto the photograph.

For a presentation this is the difference between "the system rejected your
claim" and showing exactly which boxes it found and how confident it was. The
rendered image is what the admin's evidence toggle displays.

Rendered on demand and cached beside the original, because most complaints are
never opened by a human and rendering every one would be wasted work.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from PIL import Image, ImageDraw, ImageFont

from backend.services import storage_service

logger = logging.getLogger(__name__)

# Red for anything wrong, green for anything confirmed present, amber for the
# rest. Chosen so the meaning survives a projector and a grayscale printout.
COLOURS = {
    "contaminant": (200, 60, 60),
    "spill": (200, 60, 60),
    "unwanted": (200, 60, 60),
    "verified": (60, 130, 80),
    "neutral": (210, 150, 50),
}

_CONTAMINANT_CLASSES = {"insect", "foreign_object"}


def _font(size: int) -> ImageFont.ImageFont:
    for candidate in (
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size)
        except Exception:  # noqa: BLE001
            continue
    return ImageFont.load_default()


def _colour_for(class_name: str, highlighted: Optional[List[str]]) -> tuple:
    lowered = (class_name or "").lower()
    if lowered in _CONTAMINANT_CLASSES or lowered == "spill":
        return COLOURS["contaminant"]
    if highlighted and class_name in highlighted:
        return COLOURS["unwanted"]
    if lowered in ("safe_food", "neat"):
        return COLOURS["verified"]
    return COLOURS["neutral"]


ANNOTATED_SUFFIX = "_annotated"


def annotated_path_for(relative_image_path: str) -> str:
    path = Path(relative_image_path)
    return str(
        path.with_name(f"{path.stem}{ANNOTATED_SUFFIX}{path.suffix}")
    ).replace("\\", "/")


def source_path_for(relative_annotated_path: str) -> Optional[str]:
    """The original photo an annotated image was drawn from, if it is one.

    Annotated images are derived files with no database row of their own, so
    anything serving them has to authorise against the photo they came from.
    """
    path = Path(relative_annotated_path)
    if not path.stem.endswith(ANNOTATED_SUFFIX):
        return None
    original_stem = path.stem[: -len(ANNOTATED_SUFFIX)]
    return str(path.with_name(f"{original_stem}{path.suffix}")).replace("\\", "/")


def render(
    relative_image_path: str,
    detections: List[Dict[str, Any]],
    highlighted_classes: Optional[List[str]] = None,
    force: bool = False,
) -> Optional[str]:
    """Draw detection boxes onto a stored photo. Returns the relative path."""
    target = annotated_path_for(relative_image_path)
    if storage_service.exists(target) and not force:
        return target

    try:
        source = storage_service.resolve(relative_image_path)
        if not source.exists():
            return None

        with Image.open(source) as original:
            image = original.convert("RGB")

        draw = ImageDraw.Draw(image)
        scale = max(image.width, image.height) / 1000.0
        width = max(2, int(3 * scale))
        font = _font(max(13, int(17 * scale)))

        for detection in detections or []:
            box = detection.get("bbox")
            if not box or len(box) != 4:
                continue

            class_name = str(detection.get("class", "?"))
            confidence = float(detection.get("confidence", 0.0))
            colour = _colour_for(class_name, highlighted_classes)

            x1, y1, x2, y2 = (float(v) for v in box)
            draw.rectangle([x1, y1, x2, y2], outline=colour, width=width)

            label = f"{class_name} {confidence:.0%}"
            text_box = draw.textbbox((0, 0), label, font=font)
            text_w = text_box[2] - text_box[0]
            text_h = text_box[3] - text_box[1]
            pad = max(3, int(4 * scale))

            # Keep the label inside the frame when the box touches the top.
            label_y = max(0.0, y1 - text_h - 2 * pad)
            draw.rectangle(
                [x1, label_y, x1 + text_w + 2 * pad, label_y + text_h + 2 * pad],
                fill=colour,
            )
            draw.text((x1 + pad, label_y + pad), label, fill=(255, 255, 255), font=font)

        buffer_path = storage_service.resolve(target)
        buffer_path.parent.mkdir(parents=True, exist_ok=True)
        image.save(buffer_path, format="JPEG", quality=90)
        return target

    except Exception as exc:  # noqa: BLE001 - a rendering failure must not break the view
        logger.warning("Could not annotate %s: %s", relative_image_path, exc)
        return None
