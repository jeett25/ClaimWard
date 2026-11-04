"""Reusable foreign-object detection logic, mirroring spillage_detect/spill_core.py.

Contains no Streamlit or UI code, so the frontend can import it without side
effects. Beyond raw detections it also returns a verdict, since the question
for the complaint workflow is "is there something in this food that should not
be there".

The class names are repeated here rather than imported from config.py: the
frontend puts several backend folders on sys.path, each with its own config.py,
so importing `config` from here would pick up whichever folder came first.
"""
from pathlib import Path
import copy

import numpy as np
import cv2
from ultralytics import YOLO

FOREIGN_DIR = Path(__file__).resolve().parent
DEFAULT_MODEL_PATH = FOREIGN_DIR / "best.pt"

SAFE_CLASS = "safe_food"
CONTAMINANT_CLASSES = ("insect", "foreign_object")


def load_model(model_path=None):
    """Load the foreign-object model. Defaults to best.pt next to this file."""
    if model_path is None:
        model_path = DEFAULT_MODEL_PATH
    return YOLO(str(model_path))


def run_inference(model, image, conf=0.25, iou=0.45, imgsz=768):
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
    """Turn detections into a contamination verdict for the complaint workflow.

    Any insect or foreign-object box makes the order CONTAMINATED, whatever else
    is in the picture: a safe-food box over the rest of the plate does not cancel
    a cockroach on it. Like the spill check, the decision follows the single
    strongest contaminant box rather than a count.
    """
    insects = [d for d in detections if d["class"] == "insect"]
    objects = [d for d in detections if d["class"] == "foreign_object"]
    safe = [d for d in detections if d["class"] == SAFE_CLASS]
    contaminants = insects + objects

    if contaminants:
        verdict = "CONTAMINATED"
    elif safe:
        verdict = "SAFE"
    else:
        verdict = "INCONCLUSIVE"

    return {
        "verdict": verdict,
        "contaminated": bool(contaminants),
        "insect_regions": len(insects),
        "foreign_object_regions": len(objects),
        "safe_regions": len(safe),
        "contaminant_confidence": max(
            (d["confidence"] for d in contaminants), default=0.0),
        "safe_confidence": max((d["confidence"] for d in safe), default=0.0),
        "total_detections": len(detections),
    }
