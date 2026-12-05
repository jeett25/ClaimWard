"""Reusable spillage-detection logic, mirroring ingredients_detect/yolo_core.py.

Contains no Streamlit or UI code, so the frontend can import it without side
effects. Beyond raw detections it also returns a simple verdict, since for this
model the question is not "what is in the picture" but "is this order spilled".
"""
from pathlib import Path
import copy

import numpy as np
import cv2
from ultralytics import YOLO

SPILL_DIR = Path(__file__).resolve().parent
DEFAULT_MODEL_PATH = SPILL_DIR / "best.pt"

SPILL_CLASS = "spill"
NEAT_CLASS = "neat"


def load_model(model_path=None):
    """Load the spillage model. Defaults to best.pt next to this file."""
    if model_path is None:
        model_path = DEFAULT_MODEL_PATH
    return YOLO(str(model_path))


def run_inference(model, image, conf=0.25, iou=0.45, imgsz=640):
    """Run the detector once. Returns raw result, detection dicts, original BGR."""
    img_rgb = np.array(image.convert("RGB"))
    img_bgr = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2BGR)

    results = model.predict(
        source=img_bgr,
        conf=conf,
        iou=iou,
        imgsz=imgsz,
        verbose=False,
    )
    r = results[0]

    detections = []
    if len(r.boxes) > 0:
        for i, box in enumerate(r.boxes):
            detections.append({
                "idx": i,
                "class": r.names[int(box.cls)],
                "confidence": float(box.conf),
                "bbox": box.xyxy[0].tolist(),
            })

    return r, detections, img_bgr


def render_annotated(raw_result, original_bgr, selected_classes=None):
    """Draw boxes, optionally filtered. selected_classes=None means draw all."""
    if selected_classes is None:
        annotated_bgr = raw_result.plot(line_width=2, font_size=14)
    else:
        filtered_result = copy.deepcopy(raw_result)
        if len(filtered_result.boxes) > 0:
            class_ids = filtered_result.boxes.cls.cpu().numpy().astype(int)
            class_names_per_box = [filtered_result.names[i] for i in class_ids]
            keep_mask = np.array(
                [name in selected_classes for name in class_names_per_box]
            )
            if keep_mask.any():
                filtered_result.boxes = filtered_result.boxes[keep_mask]
                annotated_bgr = filtered_result.plot(line_width=2, font_size=14)
            else:
                annotated_bgr = original_bgr.copy()
        else:
            annotated_bgr = original_bgr.copy()

    return cv2.cvtColor(annotated_bgr, cv2.COLOR_BGR2RGB)


def summarise(detections):
    """Turn detections into a spill verdict for the complaint workflow.

    The decision is driven by the highest-confidence spill box rather than by
    counting, because one clear spill matters more than several faint ones.
    """
    spills = [d for d in detections if d["class"] == SPILL_CLASS]
    neats = [d for d in detections if d["class"] == NEAT_CLASS]

    spill_confidence = max((d["confidence"] for d in spills), default=0.0)
    neat_confidence = max((d["confidence"] for d in neats), default=0.0)

    if spills:
        verdict = "SPILL DETECTED"
        spill_detected = True
    elif neats:
        verdict = "NO SPILL"
        spill_detected = False
    else:
        verdict = "INCONCLUSIVE"
        spill_detected = False

    return {
        "verdict": verdict,
        "spill_detected": spill_detected,
        "spill_regions": len(spills),
        "neat_regions": len(neats),
        "spill_confidence": spill_confidence,
        "neat_confidence": neat_confidence,
        "total_detections": len(detections),
    }
