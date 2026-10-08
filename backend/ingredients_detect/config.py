"""Paths for the ingredient-detection scripts.

Every path is derived from this file's location, so the project works unchanged
on any machine as long as the folder structure is intact. Nothing here is
specific to one computer, and no path is ever hardcoded to /content or /Users.

Validation and device helpers live in backend/yolo_common.py, shared with the
spillage backend.
"""
from __future__ import annotations

import sys
from pathlib import Path

# backend/ingredients_detect/config.py -> repo root is two levels up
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
BASE_DATASET_DIR = DATA_DIR / "ingredients_detect"      # original Roboflow export
MERGED_DATASET_DIR = DATA_DIR / "ingredients_merged"    # original + FoodSeg103
FOODSEG_RAW_DIR = DATA_DIR / "foodseg103_raw"           # downloaded .parquet files

TOOLS_DIR = BACKEND_DIR / "dataset_tools"
CLASS_MAPPING_PATH = TOOLS_DIR / "class_mapping.json"

RUNS_DIR = ROOT_DIR / "runs" / "ingredients"            # training outputs
DEPLOY_WEIGHTS = BACKEND_DIR / "best.pt"                # weights the app loads
