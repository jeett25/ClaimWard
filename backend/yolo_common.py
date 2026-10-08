"""Helpers shared by the two YOLO backends (ingredients_detect, spillage_detect).

Kept as a single module next to the backend folders rather than a package, so
backend/ still holds exactly three model folders. Both configs import from here
instead of duplicating the validation logic.
"""
from __future__ import annotations

from pathlib import Path

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
SPLITS = ("train", "valid", "test")


def pick_device(requested: str = "auto") -> str:
    """Resolve 'auto' to CUDA, then Apple MPS, then CPU."""
    if requested != "auto":
        return requested
    import torch

    if torch.cuda.is_available():
        return "0"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def is_cuda(device: str) -> bool:
    return device not in ("cpu", "mps")


def preflight_dataset(data_yaml: Path, require_test: bool = False) -> dict:
    """Validate a dataset before a long training run.

    A multi-hour run that dies on a malformed label is wasted time, so this
    checks the cheap failure modes up front: yaml present and consistent, split
    folders populated, label lines well formed, class ids inside range, boxes
    normalised.

    Raises SystemExit with an explanation if anything is wrong.
    """
    import yaml

    if not data_yaml.is_file():
        raise SystemExit(f"data.yaml not found: {data_yaml}")

    cfg = yaml.safe_load(data_yaml.read_text())
    names = cfg.get("names")
    if isinstance(names, dict):  # ultralytics also accepts {id: name}
        names = [names[k] for k in sorted(names)]
    if not names:
        raise SystemExit(f"{data_yaml}: no 'names' entry")

    nc = cfg.get("nc", len(names))
    if nc != len(names):
        raise SystemExit(f"{data_yaml}: nc={nc} but {len(names)} names listed")

    root = data_yaml.parent
    base = cfg.get("path", ".")
    base_dir = Path(base) if Path(base).is_absolute() else (root / base).resolve()

    report = {"classes": len(names), "splits": {}}
    needed = ["train", "val"] + (["test"] if require_test else [])
    for key in needed:
        rel = cfg.get(key)
        if not rel:
            raise SystemExit(f"{data_yaml}: missing '{key}' entry")
        img_dir = Path(rel) if Path(rel).is_absolute() else (base_dir / rel)
        if not img_dir.is_dir():
            raise SystemExit(f"{data_yaml}: '{key}' folder does not exist: {img_dir}")

        images = [p for p in img_dir.iterdir() if p.suffix.lower() in IMAGE_EXTS]
        if not images:
            raise SystemExit(f"{data_yaml}: '{key}' folder has no images: {img_dir}")

        lbl_dir = img_dir.parent / "labels"
        problems: list[str] = []
        boxes = missing = 0
        for p in images:
            lbl = lbl_dir / f"{p.stem}.txt"
            if not lbl.is_file():
                missing += 1
                continue
            for n, line in enumerate(lbl.read_text().splitlines(), 1):
                line = line.strip()
                if not line:
                    continue
                parts = line.split()
                if len(parts) != 5:
                    problems.append(f"{lbl.name}:{n} has {len(parts)} values, expected 5")
                    continue
                try:
                    cid = int(parts[0])
                    vals = [float(v) for v in parts[1:]]
                except ValueError:
                    problems.append(f"{lbl.name}:{n} non-numeric")
                    continue
                boxes += 1
                if not 0 <= cid < len(names):
                    problems.append(
                        f"{lbl.name}:{n} class id {cid} outside 0..{len(names) - 1}"
                    )
                if any(not 0.0 <= v <= 1.0 for v in vals) or vals[2] <= 0 or vals[3] <= 0:
                    problems.append(f"{lbl.name}:{n} coords not normalised: {vals}")

        if problems:
            raise SystemExit(
                f"{data_yaml}: '{key}' has {len(problems)} bad label line(s). First few:\n  "
                + "\n  ".join(problems[:10])
            )
        report["splits"][key] = {
            "images": len(images), "boxes": boxes, "images_without_label": missing
        }
    return report
