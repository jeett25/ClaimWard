"""Paths for the spillage-detection scripts.

Mirrors backend/ingredients_detect/config.py. Every path is derived from this
file's location, so the project runs unchanged on any machine with the repo
checked out. Validation and device helpers come from backend/yolo_common.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

# backend/spillage_detect/config.py -> repo root is two levels up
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
RAW_DATASET_DIR = DATA_DIR / "spillage"           # original Roboflow export
DATASET_DIR = DATA_DIR / "spillage_prepared"      # re-split, training-ready

TOOLS_DIR = BACKEND_DIR / "dataset_tools"
RUNS_DIR = ROOT_DIR / "runs" / "spillage"         # training outputs
DEPLOY_WEIGHTS = BACKEND_DIR / "best.pt"          # weights the app loads

CLASS_NAMES = ["neat", "spill"]
