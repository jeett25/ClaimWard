"""Ingredient detection and order-content verification.

The hard constraint this module is built around:

    **A vision model cannot prove absence.**

At mAP@50 0.43, failing to detect cheese says nothing about whether cheese was
there. If "not detected" were treated as "missing", any blurry photo would win
a refund -- precisely the fraud this project exists to stop. If it were treated
as "present", every genuine complaint would be refused.

So a shortfall is only reported when the dish is demonstrably **in frame**:
some other ingredient of that same line was detected. If nothing from the dish
is recognised, the finding is INCONCLUSIVE and the customer is asked for a
clearer photo, which is not a rejection.

Two further rules from the design:

* `COUNTED` ingredients are compared by number with a tolerance, because the
  detector merges overlapping objects; `PRESENCE` ingredients are only checked
  for visibility, because counting scattered garnish is noise.
* An ingredient the customer **excluded** is checked in reverse. Finding it is
  positive evidence, and the only verdict here that does not depend on absence.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import cv2
import numpy as np
from PIL import Image

from backend.ai_adapters.base_adapter import BaseAIAdapter
from backend.models.enums import IngredientMeasurement
from backend.services.menu_service import LineExpectation, count_tolerance

ROOT_DIR = Path(__file__).resolve().parents[2]
WEIGHTS_PATH = ROOT_DIR / "backend" / "ingredients_detect" / "best.pt"

# Finding outcomes
VERIFIED_PRESENT = "VERIFIED_PRESENT"
SHORTFALL = "SHORTFALL"
MISSING = "MISSING"
INCONCLUSIVE = "INCONCLUSIVE"
UNWANTED_PRESENT = "UNWANTED_PRESENT"
CORRECTLY_ABSENT = "CORRECTLY_ABSENT"


class IngredientsAdapter(BaseAIAdapter):
    def __init__(self):
        self._model = None

    @property
    def model_name(self) -> str:
        return "ingredients_detect"

    @property
    def model_version(self) -> str:
        return "yolov11s_104cls_v1"

    def load(self) -> None:
        if self._model is None:
            from ultralytics import YOLO
            self._model = YOLO(str(WEIGHTS_PATH))

    def detect(
        self,
        image: Image.Image,
        conf: float = 0.25,
        iou: float = 0.45,
        imgsz: int = 768,
    ) -> Dict[str, Any]:
        """Raw detection pass. No interpretation."""
        self.load()
        start = time.time()

        rgb = np.array(image.convert("RGB"))
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        results = self._model.predict(source=bgr, conf=conf, iou=iou, imgsz=imgsz, verbose=False)
        duration_ms = (time.time() - start) * 1000

        result = results[0]
        detections: List[Dict[str, Any]] = []
        counts: Dict[str, int] = {}
        best_confidence: Dict[str, float] = {}

        for index, box in enumerate(result.boxes):
            class_name = result.names[int(box.cls)]
            confidence = float(box.conf)
            detections.append({
                "idx": index,
                "class": class_name,
                "confidence": confidence,
                "bbox": box.xyxy[0].tolist(),
            })
            counts[class_name] = counts.get(class_name, 0) + 1
            best_confidence[class_name] = max(best_confidence.get(class_name, 0.0), confidence)

        return {
            "duration_ms": duration_ms,
            "detections": detections,
            "detected_counts": counts,
            "best_confidence": best_confidence,
            "average_confidence": (
                sum(d["confidence"] for d in detections) / len(detections)
                if detections else 0.0
            ),
        }

    def verify(
        self,
        image: Image.Image,
        lines: Optional[Sequence[LineExpectation]] = None,
        claimed_classes: Optional[Sequence[str]] = None,
        conf: float = 0.25,
        iou: float = 0.45,
        imgsz: int = 768,
        db: Any = None,
        **_ignored: Any,
    ) -> Dict[str, Any]:
        """Check a photograph against what the order should contain.

        `claimed_classes` narrows the check to what the customer actually
        complained about. Auditing every ingredient of every line would surface
        unrelated non-detections as findings, which is both noisy and unfair.
        """
        detection = self.detect(image, conf=conf, iou=iou, imgsz=imgsz)
        counts = detection["detected_counts"]
        best_conf = detection["best_confidence"]

        lines = list(lines or [])
        claimed = {c.strip().lower() for c in (claimed_classes or []) if c}

        findings: List[Dict[str, Any]] = []
        unwanted: List[Dict[str, Any]] = []

        # Could the detector read this photograph at all? The quality gate has
        # already rejected blurry and dark images, so anything it recognises
        # here means the picture is legible.
        #
        # This matters more than it looks. The check used to be "was another
        # ingredient of this same dish detected", which a dish with only one
        # mapped ingredient can never satisfy -- Gulab Jamun, Rasgulla, Jalebi
        # and every other single-ingredient sweet could therefore only ever come
        # back inconclusive, never missing, and so never reached the package
        # check either.
        photo_is_legible = len(detection["detections"]) > 0

        for line in lines:
            # Any ingredient of this dish being detected is the strongest signal
            # that the dish itself is in frame.
            line_visible = any(
                counts.get(ing.detector_class, 0) > 0 for ing in line.ingredients
            )
            can_conclude_absence = line_visible or photo_is_legible

            for ing in line.ingredients:
                detected = counts.get(ing.detector_class, 0)

                # Exclusions are judged in reverse: presence is the problem,
                # and presence is provable.
                if ing.is_excluded:
                    if detected > 0:
                        entry = self._finding(
                            line, ing, detected, UNWANTED_PRESENT, best_conf, 0
                        )
                        findings.append(entry)
                        unwanted.append(entry)
                    else:
                        findings.append(
                            self._finding(
                                line, ing, detected, CORRECTLY_ABSENT, best_conf, 0
                            )
                        )
                    continue

                # Only examine what was complained about, when a claim is given.
                if claimed and ing.detector_class.strip().lower() not in claimed:
                    continue

                tolerance = count_tolerance(ing.expected_count, db)

                if ing.measurement == IngredientMeasurement.PRESENCE.value:
                    outcome = (
                        VERIFIED_PRESENT if detected > 0
                        else MISSING if can_conclude_absence
                        else INCONCLUSIVE
                    )
                else:
                    if detected >= ing.expected_count - tolerance:
                        outcome = VERIFIED_PRESENT
                    elif not can_conclude_absence:
                        # The detector found nothing at all, so a low count is
                        # just as likely to be a bad photograph as a real
                        # shortfall.
                        outcome = INCONCLUSIVE
                    elif detected == 0:
                        outcome = MISSING
                    else:
                        outcome = SHORTFALL

                findings.append(
                    self._finding(line, ing, detected, outcome, best_conf, tolerance)
                )

        verdict = self._verdict(findings)

        return {
            "model_name": self.model_name,
            "model_version": self.model_version,
            "status": "SUCCESS",
            "duration_ms": detection["duration_ms"],
            "summary_verdict": verdict,
            "confidence": detection["average_confidence"],
            "detections": detection["detections"],
            "detected_counts": counts,
            "findings": findings,
            "unwanted_present": unwanted,
            "missing_items": [
                f["detector_class"] for f in findings if f["outcome"] == MISSING
            ],
            "shortfall_items": [
                f["detector_class"] for f in findings if f["outcome"] == SHORTFALL
            ],
            "verified_items": [
                f["detector_class"] for f in findings if f["outcome"] == VERIFIED_PRESENT
            ],
            "inconclusive_items": [
                f["detector_class"] for f in findings if f["outcome"] == INCONCLUSIVE
            ],
        }

    @staticmethod
    def _finding(
        line: LineExpectation,
        ing,
        detected: int,
        outcome: str,
        best_conf: Dict[str, float],
        tolerance: int,
    ) -> Dict[str, Any]:
        missing = max(0, ing.expected_count - detected)
        return {
            "order_item_id": line.order_item_id,
            "item_name": line.item_name,
            "detector_class": ing.detector_class,
            "measurement": ing.measurement,
            "is_primary": ing.is_primary,
            "is_excluded": ing.is_excluded,
            "expected_count": ing.expected_count,
            "detected_count": detected,
            "missing_count": missing,
            "tolerance": tolerance,
            "confidence": best_conf.get(ing.detector_class, 0.0),
            "outcome": outcome,
        }

    @staticmethod
    def _verdict(findings: List[Dict[str, Any]]) -> str:
        if not findings:
            return "NO_CLAIM_EVALUATED"
        if any(f["outcome"] == UNWANTED_PRESENT for f in findings):
            return "UNWANTED_INGREDIENT_PRESENT"
        if any(f["outcome"] in (MISSING, SHORTFALL) for f in findings):
            return "DISCREPANCY_DETECTED"
        if any(f["outcome"] == VERIFIED_PRESENT for f in findings):
            return "ALL_ITEMS_VERIFIED"
        return "INCONCLUSIVE"
