import time
from pathlib import Path
from typing import Any, Dict, List, Optional
import numpy as np
import cv2
from PIL import Image

from backend.ai_adapters.base_adapter import BaseAIAdapter

ROOT_DIR = Path(__file__).resolve().parents[2]
INGREDIENTS_DIR = ROOT_DIR / "backend" / "ingredients_detect"
WEIGHTS_PATH = INGREDIENTS_DIR / "best.pt"

class IngredientsAdapter(BaseAIAdapter):
    def __init__(self):
        self._model = None
        self._classes = []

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
            self._classes = list(self._model.names.values()) if hasattr(self._model, "names") else []

    def verify(
        self,
        image: Image.Image,
        expected_items: Optional[List[Dict[str, Any]]] = None,
        complaint_category: str = "MISSING_FOOD_ITEM",
        conf: float = 0.25,
        iou: float = 0.45,
        imgsz: int = 768
    ) -> Dict[str, Any]:
        self.load()
        start_time = time.time()

        img_rgb = np.array(image.convert("RGB"))
        img_bgr = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2BGR)

        results = self._model.predict(
            source=img_bgr,
            conf=conf,
            iou=iou,
            imgsz=imgsz,
            verbose=False
        )
        duration_ms = (time.time() - start_time) * 1000

        r = results[0]
        detections = []
        detected_counts = {}

        if len(r.boxes) > 0:
            for i, box in enumerate(r.boxes):
                cls_name = r.names[int(box.cls)]
                confidence = float(box.conf)
                bbox = box.xyxy[0].tolist()
                detections.append({
                    "idx": i,
                    "class": cls_name,
                    "confidence": confidence,
                    "bbox": bbox
                })
                detected_counts[cls_name] = detected_counts.get(cls_name, 0) + 1

        avg_conf = (
            sum(d["confidence"] for d in detections) / len(detections)
            if detections else 0.0
        )

        # Match against expected items
        item_verifications = []
        missing_items = []
        verified_items = []
        unsupported_items = []

        if expected_items:
            for item in expected_items:
                item_name = item.get("item_name", "Unknown Item")
                exp_classes = item.get("expected_classes", [])
                expected_qty = item.get("quantity", 1)

                if not exp_classes:
                    unsupported_items.append(item_name)
                    item_verifications.append({
                        "item_name": item_name,
                        "status": "UNSUPPORTED_CLASS",
                        "expected_quantity": expected_qty,
                        "detected_quantity": 0,
                        "details": "No detector class mapped for this item"
                    })
                    continue

                # Check if expected classes appear in detections
                matched_count = 0
                for exp_cls in exp_classes:
                    cnt = detected_counts.get(exp_cls, 0)
                    if cnt > 0:
                        matched_count = max(matched_count, cnt)

                if matched_count >= expected_qty:
                    verified_items.append(item_name)
                    item_verifications.append({
                        "item_name": item_name,
                        "status": "VERIFIED_PRESENT",
                        "expected_quantity": expected_qty,
                        "detected_quantity": matched_count
                    })
                elif matched_count > 0:
                    missing_items.append(item_name)
                    item_verifications.append({
                        "item_name": item_name,
                        "status": "PARTIAL_QUANTITY",
                        "expected_quantity": expected_qty,
                        "detected_quantity": matched_count
                    })
                else:
                    missing_items.append(item_name)
                    item_verifications.append({
                        "item_name": item_name,
                        "status": "MISSING",
                        "expected_quantity": expected_qty,
                        "detected_quantity": 0
                    })

        # Determine summary verdict
        if unsupported_items and not missing_items and not verified_items:
            verdict = "UNSUPPORTED_EVALUATION"
        elif missing_items:
            verdict = "DISCREPANCY_DETECTED"
        elif verified_items:
            verdict = "ALL_ITEMS_VERIFIED"
        else:
            verdict = "INCONCLUSIVE"

        return {
            "model_name": self.model_name,
            "model_version": self.model_version,
            "status": "SUCCESS",
            "duration_ms": duration_ms,
            "summary_verdict": verdict,
            "confidence": avg_conf,
            "detections": detections,
            "detected_counts": detected_counts,
            "item_verifications": item_verifications,
            "missing_items": missing_items,
            "verified_items": verified_items,
            "unsupported_items": unsupported_items
        }
