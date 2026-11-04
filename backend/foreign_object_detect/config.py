"""Paths for the foreign-object detection scripts.

Mirrors backend/spillage_detect/config.py. Every path is derived from this
file's location, so the project runs unchanged on any machine with the repo
checked out. Validation and device helpers come from backend/yolo_common.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

# backend/foreign_object_detect/config.py -> repo root is two levels up
BACKEND_DIR = Path(__file__).resolve().parent
ROOT_DIR = BACKEND_DIR.parents[1]

sys.path.insert(0, str(BACKEND_DIR.parent))  # backend/
from yolo_common import (  # noqa: E402,F401  (re-exported for the scripts)
    IMAGE_EXTS,
    SPLITS,
    describe_device,
    ensure_gpu,
    is_cuda,
    pick_device,
    preflight_dataset,
)

DATA_DIR = ROOT_DIR / "data"
RAW_DATASET_DIR = DATA_DIR / "foreign_object"            # Roboflow export (augmented)
DATASET_DIR = DATA_DIR / "foreign_object_prepared"       # re-split, training-ready

TOOLS_DIR = BACKEND_DIR / "dataset_tools"
RUNS_DIR = ROOT_DIR / "runs" / "foreign_object"          # training outputs
DEPLOY_WEIGHTS = BACKEND_DIR / "best.pt"                 # weights the app loads

# The class names the app's verdict logic relies on. Their *ids* are not fixed
# here: Roboflow sorts names alphabetically, so the order is read from the
# export's data.yaml and only the set of names is checked against this list.
SAFE_CLASS = "safe_food"
CONTAMINANT_CLASSES = ("insect", "foreign_object")
CLASS_NAMES = [SAFE_CLASS, *CONTAMINANT_CLASSES]
