"""Verify the environment before starting any long job.

Run this first on a new machine. It checks that the packages import, that a GPU
is actually usable, and that the datasets are where the scripts expect them --
all the things that otherwise fail only after a long download or hours into a
training run.

    python check_env.py
"""
from __future__ import annotations

import importlib
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

OK, WARN, FAIL = "  OK  ", " WARN ", " FAIL "
problems: list[str] = []
warnings: list[str] = []


def line(status: str, label: str, detail: str = "") -> None:
    print(f"[{status}] {label}{'  ' + detail if detail else ''}")


def check_packages() -> None:
    print("\n--- Packages")
    required = ["torch", "torchvision", "ultralytics", "cv2", "numpy",
                "pandas", "PIL", "yaml", "pyarrow", "streamlit", "sklearn", "tqdm"]
    for name in required:
        try:
            mod = importlib.import_module(name)
            version = getattr(mod, "__version__", "")
            line(OK, name, version)
        except ImportError:
            line(FAIL, name, "not installed")
            problems.append(f"{name} is missing - run: pip install -r requirements.txt")

    try:
        importlib.import_module("roboflow")
        line(OK, "roboflow", "(dataset download)")
    except ImportError:
        line(WARN, "roboflow", "not installed - only needed to download from Roboflow")
        warnings.append("pip install roboflow  (needed for download_roboflow.py)")


def check_gpu() -> None:
    print("\n--- Compute")
    try:
        import torch
    except ImportError:
        return

    line(OK, "torch", torch.__version__)
    cuda_build = torch.version.cuda
    if torch.cuda.is_available():
        line(OK, "CUDA available", f"built against CUDA {cuda_build}")
        for i in range(torch.cuda.device_count()):
            p = torch.cuda.get_device_properties(i)
            vram = p.total_memory / 1024 ** 3
            line(OK, f"  gpu {i}", f"{p.name}  {vram:.1f} GB")
            if vram < 8:
                warnings.append(
                    f"gpu {i} has {vram:.1f} GB - use a smaller --batch (or --batch -1)"
                )
    elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        line(WARN, "Apple MPS", "usable, but far slower than CUDA for long runs")
        warnings.append("No CUDA GPU - fine for smoke tests, not for a full run")
    else:
        line(FAIL, "No GPU", f"torch built with CUDA: {cuda_build or 'NO (cpu-only build)'}")
        note = ""
        if platform.system() == "Windows":
            note = ("On Windows the default PyPI torch wheels are CPU-only, so this "
                    "is expected after a plain install. Install the CUDA build:\n")
        else:
            note = "No usable GPU. If this machine has an NVIDIA card:\n"
        problems.append(
            note
            + "       pip uninstall -y torch torchvision\n"
            + "       pip install torch==2.13.0 torchvision==0.28.0 "
            + "--index-url https://download.pytorch.org/whl/cu126"
        )


def check_datasets() -> None:
    print("\n--- Datasets")
    targets = [
        ("data/spillage", "raw spillage export", "unzip spillage_data.zip"),
        ("data/spillage_prepared", "prepared spillage split",
         "python backend/spillage_detect/dataset_tools/prepare_dataset.py"),
        ("data/foreign_object", "raw foreign-object export",
         "unzip the Roboflow export into data/foreign_object/"),
        ("data/foreign_object_prepared", "prepared foreign-object split",
         "python backend/foreign_object_detect/dataset_tools/prepare_dataset.py"),
        ("data/siamese/orders", "siamese package photos",
         "only needed to refit the package verifier"),
        ("data/ingredients_detect", "Roboflow ingredient dataset",
         "python backend/ingredients_detect/dataset_tools/download_roboflow.py"),
        ("data/foodseg103_raw", "FoodSeg103 parquet files", "see docs/TRAINING.md step 5"),
        ("data/ingredients_merged", "merged 104-class dataset",
         "python backend/ingredients_detect/dataset_tools/foodseg_to_yolo.py"),
    ]
    for rel, label, how in targets:
        path = ROOT / rel
        if not path.is_dir():
            line(WARN, label, f"missing ({rel})")
            warnings.append(f"{label} not present yet -> {how}")
            continue
        images = sum(1 for _ in path.rglob("*.jpg")) + sum(1 for _ in path.rglob("*.png"))
        extra = f"{images} images" if images else "no images yet"
        line(OK, label, f"{rel}  ({extra})")


def check_weights() -> None:
    print("\n--- Weights")
    for rel, label, deploy_cmd in [
        ("backend/ingredients_detect/best.pt", "ingredient model",
         "python backend/ingredients_detect/train.py --deploy-only"),
        ("backend/spillage_detect/best.pt", "spillage model",
         "python backend/spillage_detect/train.py --deploy-only"),
        ("backend/foreign_object_detect/best.pt", "foreign-object model",
         "python backend/foreign_object_detect/train.py --deploy-only"),
    ]:
        path = ROOT / rel
        if not path.is_file():
            line(WARN, label, f"not deployed yet ({rel})")
            warnings.append(f"{label} not deployed -> {deploy_cmd}")
            continue

        size = path.stat().st_size / 1024 ** 2
        # Report the class count: it is the quickest way to spot weights that
        # were trained but never copied over, which looks like a broken model
        # rather than a stale one.
        detail = f"{rel}  ({size:.1f} MB"
        try:
            import torch

            ckpt = torch.load(path, map_location="cpu", weights_only=False)
            names = (ckpt.get("model") and getattr(ckpt["model"], "names", None)) or {}
            if names:
                detail += f", {len(names)} classes"
        except Exception:  # noqa: BLE001 - a readable size is still useful
            pass
        line(OK, label, detail + ")")


def main() -> None:
    print("=" * 60)
    print("ENVIRONMENT CHECK")
    print("=" * 60)
    print(f"repo:   {ROOT}")
    print(f"python: {sys.version.split()[0]}  ({sys.executable})")
    print(f"system: {platform.system()} {platform.release()} ({platform.machine()})")

    check_packages()
    check_gpu()
    check_datasets()
    check_weights()

    print("\n" + "=" * 60)
    if problems:
        print(f"{len(problems)} BLOCKING ISSUE(S)")
        print("=" * 60)
        for p in problems:
            print(f"  - {p}")
    if warnings:
        print(f"\n{len(warnings)} note(s):")
        for w in warnings:
            print(f"  - {w}")
    if not problems:
        print("No blocking issues. Safe to proceed with docs/TRAINING.md.")
    print()
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
