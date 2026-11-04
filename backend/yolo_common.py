"""Helpers shared by the YOLO backends (ingredients_detect, spillage_detect,
foreign_object_detect).

Kept as a single module next to the backend folders rather than a package, so
backend/ holds only the model folders. Both configs import from here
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


def describe_device(device: str) -> str:
    """Human-readable device description, including GPU name and VRAM."""
    if device == "cpu":
        return "CPU (no GPU acceleration)"
    if device == "mps":
        return "Apple MPS (Metal GPU)"

    import torch

    parts = []
    for idx in str(device).split(","):
        idx = idx.strip()
        if not idx.isdigit():
            continue
        try:
            props = torch.cuda.get_device_properties(int(idx))
            parts.append(f"cuda:{idx} {props.name} "
                         f"({props.total_memory / 1024 ** 3:.1f} GB)")
        except Exception:  # noqa: BLE001 - never let a label lookup kill a run
            parts.append(f"cuda:{idx}")
    return ", ".join(parts) or f"cuda:{device}"


def ensure_gpu(device: str, allow_cpu: bool = False) -> None:
    """Refuse to start a long run on CPU unless explicitly allowed.

    The usual cause is a CPU-only PyTorch wheel: everything imports fine,
    training starts, and only days later is it obvious the GPU was never used.
    Failing loudly here is much cheaper than discovering that later.
    """
    if device != "cpu" or allow_cpu:
        return

    import torch

    import platform

    # On Windows the PyPI torch wheels are CPU-only (their CUDA dependencies are
    # marked Linux-only), so a plain `pip install -r requirements.txt` always
    # lands here. cu126 is the index that carries torch 2.13.0 for Windows.
    hint = (
        "  pip uninstall -y torch torchvision\n"
        "  pip install torch==2.13.0 torchvision==0.28.0 "
        "--index-url https://download.pytorch.org/whl/cu126\n"
    )
    if platform.system() == "Windows":
        hint = ("  On Windows the default PyPI torch wheels are CPU-only -- this is\n"
                "  expected, and you need the CUDA build:\n\n" + hint)
    else:
        hint += "  (other CUDA versions: https://pytorch.org/get-started/locally/)\n"

    raise SystemExit(
        "No GPU detected - refusing to start (training on CPU would take days).\n\n"
        f"  platform: {platform.system()}\n"
        f"  torch {torch.__version__}\n"
        f"  torch.cuda.is_available(): {torch.cuda.is_available()}\n"
        f"  built with CUDA: {torch.version.cuda or 'no - this is a CPU-only build'}\n\n"
        f"{hint}\n"
        "To train on CPU anyway, pass --allow-cpu."
    )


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
                cx, cy, bw, bh = vals
                # Corners, not the four values: a box can have every value inside
                # 0..1 and still run past an edge.
                if (bw <= 0 or bh <= 0
                        or cx - bw / 2 < -1e-6 or cx + bw / 2 > 1 + 1e-6
                        or cy - bh / 2 < -1e-6 or cy + bh / 2 > 1 + 1e-6):
                    problems.append(
                        f"{lbl.name}:{n} box extends outside the image: {vals}")

        if problems:
            raise SystemExit(
                f"{data_yaml}: '{key}' has {len(problems)} bad label line(s). First few:\n  "
                + "\n  ".join(problems[:10])
            )
        report["splits"][key] = {
            "images": len(images), "boxes": boxes, "images_without_label": missing
        }
    return report
