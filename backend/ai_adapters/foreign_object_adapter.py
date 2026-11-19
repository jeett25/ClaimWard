import time
from pathlib import Path
from typing import Any, Dict
import numpy as np
import cv2
from PIL import Image

from backend.ai_adapters.base_adapter import BaseAIAdapter

ROOT_DIR = Path(__file__).resolve().parents[2]
FOREIGN_DIR = ROOT_DIR / "backend" / "foreign_object_detect"
WEIGHTS_PATH = FOREIGN_DIR / "best.pt"

class ForeignObjectAdapter(BaseAIAdapter):
    def __init__(self):
        self._model = None

    @property
    def model_name(self) -> str:
        return "foreign_object_detect"

    @property
    def model_version(self) -> str:
        return "yolov11s_contaminant_v1"

    def load(self) -> None:
        if self._model is None:
            from ultralytics import YOLO
            self._model = YOLO(str(WEIGHTS_PATH))

    def verify(
        self,
        image: Image.Image,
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
        insects = []
        objects = []
        safe_foods = []

        if len(r.boxes) > 0:
            for i, box in enumerate(r.boxes):
                cls_name = r.names[int(box.cls)]
                confidence = float(box.conf)
                bbox = box.xyxy[0].tolist()
                det = {
                    "idx": i,
                    "class": cls_name,
                    "confidence": confidence,
                    "bbox": bbox
                }
                detections.append(det)
                if cls_name == "insect":
                    insects.append(det)
                elif cls_name == "foreign_object":
                    objects.append(det)
                elif cls_name == "safe_food":
                    safe_foods.append(det)

        contaminants = insects + objects
        contaminant_confidence = max((d["confidence"] for d in contaminants), default=0.0)
        safe_confidence = max((d["confidence"] for d in safe_foods), default=0.0)

        if contaminants:
            verdict = "CONTAMINATED"
            is_contaminated = True
            primary_conf = contaminant_confidence
        elif safe_foods:
            verdict = "SAFE"
            is_contaminated = False
            primary_conf = safe_confidence
        else:
            verdict = "INCONCLUSIVE"
            is_contaminated = False
            primary_conf = 0.0

        return {
            "model_name": self.model_name,
            "model_version": self.model_version,
            "status": "SUCCESS",
            "duration_ms": duration_ms,
            "summary_verdict": verdict,
            "is_contaminated": is_contaminated,
            "confidence": primary_conf,
            "contaminant_confidence": contaminant_confidence,
            "safe_confidence": safe_confidence,
            "detections": detections,
            "insect_count": len(insects),
            "foreign_object_count": len(objects),
            "safe_count": len(safe_foods)
        }
