"""Download the ingredient dataset from Roboflow (ported from the Colab cell).

The notebook hardcoded the API key. Here it comes from the ROBOFLOW_API_KEY
environment variable so nothing secret can ever reach git:

    export ROBOFLOW_API_KEY=xxxxxxxx          # Windows: set ROBOFLOW_API_KEY=...
    python backend/ingredients_detect/dataset_tools/download_roboflow.py

Two different projects appear in the old notebook and in the committed
data.yaml, so both are listed below. --list prints each one's class list without
downloading, which is the quick way to tell which matches the 53 classes the app
uses today.

    python .../download_roboflow.py --list
    python .../download_roboflow.py --project fraud-v2-gcy48
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import BASE_DATASET_DIR, DATA_DIR  # noqa: E402

WORKSPACE = "gauravs-workspace-askiq"

# project slug -> where it came from
KNOWN_PROJECTS = {
    "fraud-v2-gcy48": "recorded in data/ingredients_detect/data.yaml (the committed dataset)",
    "fraud-bvvrn": "used by the Colab notebook that trained the current best.pt",
}


def get_api_key() -> str:
    key = os.environ.get("ROBOFLOW_API_KEY", "").strip()
    if not key:
        raise SystemExit(
            "ROBOFLOW_API_KEY is not set.\n\n"
            '  PowerShell:   $env:ROBOFLOW_API_KEY = "your_key_here"\n'
            "  cmd.exe:      set ROBOFLOW_API_KEY=your_key_here\n"
            "  macOS/Linux:  export ROBOFLOW_API_KEY=your_key_here\n\n"
            "Find the key in Roboflow under Settings -> API Keys.\n"
            "Never paste it into a source file -- this repo is on GitHub."
        )
    return key


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", default="fraud-v2-gcy48", choices=list(KNOWN_PROJECTS),
                    help="which Roboflow project to pull")
    ap.add_argument("--version", type=int, default=4)
    ap.add_argument("--workspace", default=WORKSPACE)
    ap.add_argument("--format", default="yolov8",
                    help="yolov8 is the right export format for YOLOv11 too")
    ap.add_argument("--out-dir", type=Path, default=BASE_DATASET_DIR,
                    help="where the dataset should end up")
    ap.add_argument("--list", action="store_true",
                    help="print each known project's classes and exit (no download)")
    ap.add_argument("--keep-existing", action="store_true",
                    help="fail instead of replacing an existing --out-dir")
    args = ap.parse_args()

    try:
        from roboflow import Roboflow
    except ImportError:
        raise SystemExit(
            "The 'roboflow' package is not installed.\n"
            "  pip install roboflow"
        )

    rf = Roboflow(api_key=get_api_key())

    if args.list:
        for slug, note in KNOWN_PROJECTS.items():
            print(f"\n=== {slug}  ({note})")
            try:
                proj = rf.workspace(args.workspace).project(slug)
                version = proj.version(args.version)
                classes = getattr(proj, "classes", None)
                print(f"  versions available: {[v.version for v in proj.versions()]}")
                print(f"  images in v{args.version}: {getattr(version, 'images', '?')}")
                if classes:
                    print(f"  classes ({len(classes)}): {sorted(classes)}")
                else:
                    print("  classes: not exposed by the API; download to inspect")
            except Exception as e:  # noqa: BLE001 - surface any API/auth error plainly
                print(f"  could not read this project: {e}")
        return

    if args.out_dir.exists():
        if args.keep_existing:
            raise SystemExit(f"{args.out_dir} already exists (--keep-existing set)")
        print(f"Replacing existing {args.out_dir}")

    print(f"Downloading {args.workspace}/{args.project} v{args.version} as {args.format}")
    project = rf.workspace(args.workspace).project(args.project)
    version = project.version(args.version)

    # Roboflow picks its own folder name, so download into data/ then move it
    # into place. Keeps the on-disk layout identical on every machine.
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    dataset = version.download(args.format, location=str(DATA_DIR / "_roboflow_tmp"))
    downloaded = Path(dataset.location)

    if args.out_dir.exists():
        shutil.rmtree(args.out_dir)
    shutil.move(str(downloaded), str(args.out_dir))
    print(f"Dataset ready: {args.out_dir}")

    for split in ("train", "valid", "test"):
        img_dir = args.out_dir / split / "images"
        lbl_dir = args.out_dir / split / "labels"
        if img_dir.is_dir():
            print(f"  {split:6s} {len(list(img_dir.iterdir())):5d} images, "
                  f"{len(list(lbl_dir.iterdir())) if lbl_dir.is_dir() else 0:5d} labels")

    print("\nNext:\n"
          "  python backend/ingredients_detect/dataset_tools/analyze_dataset.py")


if __name__ == "__main__":
    main()
