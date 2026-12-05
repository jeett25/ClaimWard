"""Public model playground.

Four endpoints that run one photograph (two, for the package comparison)
through a model and hand back what it returned. No order, no conversation, no
account, no database row, and nothing written to the evidence tree.

(Starlette spools an upload above about a megabyte into a temporary file of its
own and removes it when the request ends. That is the framework's business, not
ours; what this module guarantees is that it stores nothing itself.)

This is the only unauthenticated surface in the application that accepts an
upload and spends real compute, so it is written as a hostile input:

  * a rate limit per address, declared with the `response: Response` parameter
    that slowapi's `headers_enabled` requires. Omitting it is what turned the
    chat reply into a 500 for every caller in an earlier phase, so it is
    spelled out on every endpoint here.
  * a content-type allowlist and a byte ceiling, both checked before Pillow is
    allowed anywhere near the bytes.
  * `Image.MAX_IMAGE_PIXELS`, so a small file that decompresses into a hundred
    megapixels is refused rather than eating the process.
  * a re-encode through Pillow, which drops EXIF (including GPS) and discards
    anything appended after the image data.
  * a dimension cap before inference, so the cost of a request has an upper
    bound whatever was uploaded.

Nothing here writes to the database. The import list is deliberately short:
if a future edit needs a Session, that is a sign the endpoint has stopped
being a playground.
"""

import base64
import inspect
import io
import logging
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile, status
from PIL import Image, ImageDraw, ImageFont, UnidentifiedImageError

from backend.ai_adapters.model_registry import ModelRegistry
from backend.core.ratelimit import limiter, DEMO_LIMIT

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/demo", tags=["demo"])

# A 48 megapixel ceiling. Pillow's own default is around 89 megapixels and it
# only warns; this refuses outright, well below anything that would hurt.
Image.MAX_IMAGE_PIXELS = 48_000_000

MAX_UPLOAD_BYTES = 8 * 1024 * 1024
ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_EDGE = 2000

# What the three detectors may be asked to do, and the adapter behind each.
DETECTORS = {
    "ingredients": "ingredients_detect",
    "spillage": "spillage_detect",
    "foreign-object": "foreign_object_detect",
}

# Box colour follows what the class means, not which model found it. These
# mirror the semantics in services/annotation_service.py, brightened so they
# stay legible over a photograph.
HARMFUL_CLASSES = {"insect", "foreign_object", "spill"}
BENIGN_CLASSES = {"safe_food", "neat"}
COLOUR_HARMFUL = (229, 57, 53)
COLOUR_BENIGN = (46, 125, 50)
COLOUR_NEUTRAL = (245, 158, 11)


def _colour_for(class_name: str) -> Tuple[int, int, int]:
    if class_name in HARMFUL_CLASSES:
        return COLOUR_HARMFUL
    if class_name in BENIGN_CLASSES:
        return COLOUR_BENIGN
    return COLOUR_NEUTRAL


def _refuse_oversized_body(request: Request) -> None:
    """Reject on the declared length before a byte of the body is read.

    The per-file check below runs after `await upload.read()`, which is too
    late to avoid the work. Content-Length is client-supplied and therefore a
    hint rather than a guarantee, so the real check still happens afterwards;
    this one just stops the obvious case cheaply.
    """
    declared = request.headers.get("content-length")
    if not declared:
        return
    try:
        length = int(declared)
    except ValueError:
        return
    # Two images plus multipart overhead on the comparison endpoint.
    if length > (2 * MAX_UPLOAD_BYTES) + (1024 * 1024):
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="That request is too large.",
        )


async def _read_image(upload: UploadFile, field: str) -> Image.Image:
    """Validate, read and re-encode an upload into a Pillow image."""
    if upload.content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=(
                f"{field} must be a JPEG, PNG or WebP image. "
                f"This one arrived as {upload.content_type or 'an unknown type'}."
            ),
        )

    raw = await upload.read()
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{field} was empty.",
        )
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=(
                f"{field} is {len(raw) // (1024 * 1024)}MB. "
                f"The limit is {MAX_UPLOAD_BYTES // (1024 * 1024)}MB."
            ),
        )

    try:
        with Image.open(io.BytesIO(raw)) as probe:
            # verify() settles whether the bytes are really an image, but it
            # leaves the file unusable, so the decode happens on a second pass.
            probe.verify()
        image = Image.open(io.BytesIO(raw))
        image.load()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        # Image.DecompressionBombError subclasses ValueError, so an oversized
        # canvas lands here too and is reported as an unreadable image rather
        # than leaking the limit.
        logger.info("demo: rejected an unreadable upload for %s: %s", field, exc)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{field} could not be read as an image.",
        ) from exc

    # Re-encode. This is what drops EXIF, any colour profile, and anything a
    # crafted file appended after the image data.
    image = image.convert("RGB")

    if max(image.size) > MAX_EDGE:
        image.thumbnail((MAX_EDGE, MAX_EDGE), Image.LANCZOS)

    return image


def _annotate(image: Image.Image, detections: List[Dict[str, Any]]) -> str:
    """Draw the boxes and return the result as a data URL."""
    canvas = image.copy()
    draw = ImageDraw.Draw(canvas)

    # A bitmap fallback is fine; the label is short and this avoids depending
    # on a font file being present on the host.
    font = None
    for candidate in (
        "DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        try:
            font = ImageFont.truetype(candidate, 16)
            break
        except OSError:
            continue
    if font is None:
        # Legible, just small. Better than refusing to draw a label.
        font = ImageFont.load_default()

    width = max(2, round(max(canvas.size) / 400))

    for det in detections:
        box = det.get("bbox") or []
        if len(box) != 4:
            continue
        x1, y1, x2, y2 = (float(v) for v in box)
        colour = _colour_for(det.get("class", ""))
        draw.rectangle([x1, y1, x2, y2], outline=colour, width=width)

        label = f"{det.get('class', '?')} {det.get('confidence', 0):.0%}"
        text_box = draw.textbbox((0, 0), label, font=font)
        tw = text_box[2] - text_box[0]
        th = text_box[3] - text_box[1]
        # Keep the label inside the frame when a box touches the top edge.
        ly = max(0.0, y1 - th - 6)
        draw.rectangle([x1, ly, x1 + tw + 8, ly + th + 6], fill=colour)
        draw.text((x1 + 4, ly + 3), label, fill=(255, 255, 255), font=font)

    buffer = io.BytesIO()
    canvas.save(buffer, format="JPEG", quality=88)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _tally(detections: List[Dict[str, Any]]) -> Tuple[Dict[str, int], Dict[str, float]]:
    counts: Dict[str, int] = {}
    best: Dict[str, float] = {}
    for det in detections:
        name = det.get("class", "?")
        counts[name] = counts.get(name, 0) + 1
        best[name] = max(best.get(name, 0.0), float(det.get("confidence", 0.0)))
    return counts, best


def _adapter(model_key: str):
    try:
        return ModelRegistry.get_instance().get_adapter_by_name(model_key)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/detect/{model}")
@limiter.limit(DEMO_LIMIT)
async def detect(
    request: Request,
    response: Response,
    model: str,
    image: UploadFile = File(...),
    conf: float = 0.25,
    iou: float = 0.45,
    imgsz: Optional[int] = None,
) -> Dict[str, Any]:
    """Run one photograph through one of the three detectors."""
    if model not in DETECTORS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown model. Choose one of: {', '.join(sorted(DETECTORS))}.",
        )

    # Clamp rather than reject: these come from sliders, and a caller who sends
    # conf=50 meant 0.5, not an error page.
    conf = min(max(conf, 0.01), 0.95)
    iou = min(max(iou, 0.1), 0.95)
    if imgsz is not None:
        imgsz = min(max(imgsz, 320), 1280)

    _refuse_oversized_body(request)
    picture = await _read_image(image, "image")
    adapter = _adapter(DETECTORS[model])

    # Each detector is trained at its own resolution -- 768 ingredients, 640
    # spillage, 512 foreign object -- and serving one at another's resolution
    # measures train/test mismatch rather than the model. A single shared
    # default here ran all three at 768 and quietly understated the two that
    # are not. The adapter signature is the one source of truth for this, so
    # an unset imgsz is read from it rather than restated.
    #
    # The raw `detect` pass is used for ingredients because `verify` wants the
    # order's menu lines, which a playground has none of.
    call = adapter.detect if model == "ingredients" else adapter.verify
    if imgsz is None:
        imgsz = inspect.signature(call).parameters["imgsz"].default

    try:
        result = call(picture, conf=conf, iou=iou, imgsz=imgsz)
    except Exception as exc:  # noqa: BLE001 - the model is third-party code
        logger.exception("demo: %s failed", model)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The model could not be run just now. Please try again.",
        ) from exc

    detections = result.get("detections", [])
    counts, best = _tally(detections)

    return {
        "model": {"name": adapter.model_name, "version": adapter.model_version},
        "settings": {"conf": conf, "iou": iou, "imgsz": imgsz},
        "duration_ms": round(float(result.get("duration_ms", 0.0)), 1),
        "summary_verdict": result.get("summary_verdict"),
        "detections": detections,
        "counts": result.get("detected_counts") or counts,
        "best_confidence": result.get("best_confidence") or best,
        "average_confidence": result.get(
            "average_confidence",
            (sum(d["confidence"] for d in detections) / len(detections))
            if detections
            else 0.0,
        ),
        "image_width": picture.width,
        "image_height": picture.height,
        "annotated_image": _annotate(picture, detections),
    }


@router.post("/compare/package")
@limiter.limit(DEMO_LIMIT)
async def compare_package(
    request: Request,
    response: Response,
    reference: UploadFile = File(...),
    candidate: UploadFile = File(...),
) -> Dict[str, Any]:
    """Compare two photographs of the same package.

    This model returns no boxes and no overlay. It has none to give: it reads
    both images through a frozen feature extractor and weighs three similarity
    measures, so its answer is a probability, not a location.
    """
    _refuse_oversized_body(request)
    reference_image = await _read_image(reference, "reference")
    candidate_image = await _read_image(candidate, "candidate")
    adapter = _adapter("siamese")

    try:
        result = adapter.verify(reference_image, candidate_image)
    except Exception as exc:  # noqa: BLE001
        logger.exception("demo: package comparison failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "The comparison could not be run just now. The first request "
                "after a restart also downloads the feature extractor, which "
                "takes a while."
            ),
        ) from exc

    return {
        "model": {"name": adapter.model_name, "version": adapter.model_version},
        "duration_ms": round(float(result.get("duration_ms", 0.0)), 1),
        "summary_verdict": result.get("summary_verdict"),
        "changed": bool(result.get("tampering_detected")),
        "same_probability": result.get("same_probability"),
        "threshold": result.get("threshold"),
        "decision_margin": (
            float(result.get("same_probability", 0.0))
            - float(result.get("threshold", 0.0))
        ),
        "similarities": {
            "global": result.get("global_similarity"),
            "patch": result.get("patch_similarity"),
            "patch_worst": result.get("patch_worst"),
        },
    }
