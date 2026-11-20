"""Photo quality gate.

A dark or blurry photograph used to degrade silently: the detector simply found
fewer things, which is indistinguishable from "the item was missing". That is
the worst possible failure mode here, because it turns a camera problem into a
refund decision.

So four cheap checks run **before any model**, and a failure tells the customer
exactly what is wrong and asks for a retake. A quality failure is not a
rejection and does not burn a retry -- see docs/COMPLAINT_SYSTEM_DESIGN.md
section 13.

Thresholds come from admin settings and default deliberately generous. Set them
too strict and an honest customer in a dim room loops until their complaint is
closed; that is the one place where tightening the rules punishes honest users.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import cv2
import numpy as np
from PIL import Image
from sqlalchemy.orm import Session

from backend.services import settings_service


@dataclass
class QualityIssue:
    code: str
    message: str


@dataclass
class QualityReport:
    passed: bool
    issues: List[QualityIssue] = field(default_factory=list)
    metrics: Dict[str, float] = field(default_factory=dict)

    @property
    def primary_message(self) -> Optional[str]:
        return self.issues[0].message if self.issues else None

    def to_dict(self) -> Dict[str, object]:
        return {
            "passed": self.passed,
            "issues": [{"code": i.code, "message": i.message} for i in self.issues],
            "metrics": {k: round(v, 2) for k, v in self.metrics.items()},
        }


def assess(image: Image.Image, db: Optional[Session] = None) -> QualityReport:
    """Judge whether a photograph is worth running a model on."""
    # Fall back to the declared defaults rather than repeating the numbers: a
    # second copy here is how the no-database path ends up disagreeing with the
    # configured one.
    defaults = settings_service.DEFAULTS

    def setting(key, caster):
        fallback = defaults[key]
        if db is None:
            return caster(fallback)
        getter = (
            settings_service.get_int if caster is int else settings_service.get_float
        )
        return getter(db, key, fallback)

    blur_threshold = setting(settings_service.BLUR_THRESHOLD, float)
    min_brightness = setting(settings_service.MIN_BRIGHTNESS, float)
    max_brightness = setting(settings_service.MAX_BRIGHTNESS, float)
    max_clipped = setting(settings_service.MAX_CLIPPED_FRACTION, float)
    min_dimension = setting(settings_service.MIN_IMAGE_DIMENSION, int)

    rgb = np.array(image.convert("RGB"))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    height, width = gray.shape

    # Variance of the Laplacian: low variance means few sharp edges, i.e. blur.
    blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    brightness = float(gray.mean())
    contrast = float(gray.std())
    clipped_dark = float((gray <= 5).mean())
    clipped_bright = float((gray >= 250).mean())

    metrics = {
        "blur_score": blur_score,
        "brightness": brightness,
        "contrast": contrast,
        "clipped_dark_fraction": clipped_dark,
        "clipped_bright_fraction": clipped_bright,
        "width": float(width),
        "height": float(height),
    }

    issues: List[QualityIssue] = []

    if min(width, height) < min_dimension:
        issues.append(QualityIssue(
            "TOO_SMALL",
            "This photo is too small to analyse. Please take it again with your camera.",
        ))

    # A frame captured before the camera started is uniformly black. It is not
    # merely dark -- there is nothing in it at all.
    if brightness < 2.0 and contrast < 2.0:
        issues.append(QualityIssue(
            "BLANK_IMAGE",
            "This photo came out blank. Please wait for the camera preview to appear, then take it again.",
        ))
    elif brightness < min_brightness or clipped_dark > max_clipped:
        issues.append(QualityIssue(
            "TOO_DARK",
            "This photo is too dark to analyse. Please retake it somewhere brighter.",
        ))
    elif brightness > max_brightness or clipped_bright > max_clipped:
        issues.append(QualityIssue(
            "TOO_BRIGHT",
            "This photo is washed out by glare. Please retake it without direct light on the food.",
        ))

    if blur_score < blur_threshold:
        issues.append(QualityIssue(
            "TOO_BLURRY",
            "This photo is too blurry to analyse. Hold the camera steady and take it again.",
        ))

    return QualityReport(passed=not issues, issues=issues, metrics=metrics)
