import time
from pathlib import Path
from typing import Any, Dict
import numpy as np
import cv2
from PIL import Image

from backend.ai_adapters.base_adapter import BaseAIAdapter

ROOT_DIR = Path(__file__).resolve().parents[2]
SPILLAGE_DIR = ROOT_DIR / "backend" / "spillage_detect"
WEIGHTS_PATH = SPILLAGE_DIR / "best.pt"

class SpillageAdapter(BaseAIAdapter):
    def __init__(self):
        self._model = None

    @property
    def model_name(self) -> str:
        return "spillage_detect"

    @property
    def model_version(self) -> str:
        return "yolov11s_spill_v1"

    def load(self) -> None:
        if self._model is None:
            from ultralytics import YOLO
            self._model = YOLO(str(WEIGHTS_PATH))

    def verify(
        self,
        image: Image.Image,
        conf: float = 0.25,
        iou: float = 0.45,
        imgsz: int = 640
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
        spills = []
        neats = []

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
                if cls_name == "spill":
                    spills.append(det)
                elif cls_name == "neat":
                    neats.append(det)

        spill_confidence = max((d["confidence"] for d in spills), default=0.0)
        neat_confidence = max((d["confidence"] for d in neats), default=0.0)

        if spills:
            verdict = "SPILL DETECTED"
            spill_detected = True
            primary_conf = spill_confidence
        elif neats:
            verdict = "NO SPILL"
            spill_detected = False
            primary_conf = neat_confidence
        else:
            verdict = "INCONCLUSIVE"
            spill_detected = False
            primary_conf = 0.0

        return {
            "model_name": self.model_name,
            "model_version": self.model_version,
            "status": "SUCCESS",
            "duration_ms": duration_ms,
            "summary_verdict": verdict,
            "spill_detected": spill_detected,
            "confidence": primary_conf,
            "spill_confidence": spill_confidence,
            "neat_confidence": neat_confidence,
            "detections": detections,
            "spill_count": len(spills),
            "neat_count": len(neats)
        }
