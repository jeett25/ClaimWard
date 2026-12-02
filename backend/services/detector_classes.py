"""The vocabulary of the ingredient detector.

A restaurant may only map a dish to classes this model can actually detect.
Anything outside this list is undetectable, so letting it be entered would
produce menu items whose complaints can never be verified -- which is exactly
the failure mode the expected-multiset check exists to avoid.

The list is read from a small committed YAML file rather than by loading the
weights, which would pull in torch and ultralytics to answer what is really a
static question. verify_against_weights() below re-checks the two agree, on
demand, and must be run after any retrain.

It deliberately reads `backend/ingredients_detect/classes.yaml` and not the
merged dataset's `data.yaml`. The dataset copy was the original source, but
.gitignore excludes `data/ingredients_merged/` as a generated artifact, so
reclaiming disk space by deleting the dataset also deleted the class list and
left the backend unable to validate any menu mapping. Runtime configuration
should not depend on a generated, untracked file.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

import yaml

ROOT_DIR = Path(__file__).resolve().parents[2]
CLASS_SOURCE = ROOT_DIR / "backend" / "ingredients_detect" / "classes.yaml"

DETECTOR_MODEL = "ingredients_detect"


@lru_cache(maxsize=1)
def get_detector_classes() -> tuple[str, ...]:
    """Class names in model index order. Order matters: index == class id."""
    if not CLASS_SOURCE.exists():
        raise FileNotFoundError(
            f"Detector class list not found at {CLASS_SOURCE}. This file is "
            "committed to the repository; if it is missing it can be "
            "regenerated from the names embedded in "
            "backend/ingredients_detect/best.pt."
        )

    data = yaml.safe_load(CLASS_SOURCE.read_text())
    names = data.get("names")

    if isinstance(names, dict):  # ultralytics also accepts {id: name}
        names = [names[key] for key in sorted(names)]
    if not names:
        raise ValueError(f"{CLASS_SOURCE} contains no 'names' entry.")

    declared = data.get("nc", len(names))
    if declared != len(names):
        raise ValueError(
            f"{CLASS_SOURCE}: nc={declared} but {len(names)} names are listed."
        )

    return tuple(str(n) for n in names)


@lru_cache(maxsize=1)
def _lookup() -> Dict[str, str]:
    """Case-insensitive, whitespace-tolerant name -> canonical name."""
    return {name.strip().lower(): name for name in get_detector_classes()}


def is_valid_class(name: str) -> bool:
    return (name or "").strip().lower() in _lookup()


def normalise_class(name: str) -> Optional[str]:
    """Canonical spelling of a class, or None if the model does not know it.

    Used when the orchestrator maps a customer's words ("cheese") onto a class
    -- it must resolve to something real or be treated as unmapped.
    """
    return _lookup().get((name or "").strip().lower())


def invalid_classes(names: List[str]) -> List[str]:
    """Which of these are not detectable. Empty list means all are fine."""
    return [n for n in names if not is_valid_class(n)]


def as_options() -> List[Dict[str, object]]:
    """Payload for the restaurant's ingredient picker."""
    return [
        {"index": index, "name": name}
        for index, name in enumerate(get_detector_classes())
    ]


def verify_against_weights(weights_path: Optional[Path] = None) -> Dict[str, object]:
    """Confirm the class list still matches the trained model.

    Loads torch and ultralytics, so this is a maintenance check rather than
    something to call on a request. Run it after any retrain: if classes.yaml
    and the weights disagree, every ingredient mapping silently points at the
    wrong class.
    """
    from ultralytics import YOLO

    path = weights_path or (ROOT_DIR / "backend" / "ingredients_detect" / "best.pt")
    model = YOLO(str(path))
    model_names = [model.names[i] for i in sorted(model.names)]
    yaml_names = list(get_detector_classes())

    mismatches = [
        {"index": i, "weights": a, "class_file": b}
        for i, (a, b) in enumerate(zip(model_names, yaml_names))
        if a != b
    ]

    return {
        "weights_classes": len(model_names),
        "class_file_classes": len(yaml_names),
        "matches": model_names == yaml_names,
        "mismatches": mismatches,
    }
