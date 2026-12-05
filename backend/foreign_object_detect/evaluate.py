"""Evaluate trained foreign-object weights on a dataset split.

With only three classes the per-class table is short, so this also prints the
confusion-matrix location -- *which way* the model is wrong matters more than
the headline mAP. An insect or foreign object predicted as `safe_food` (or
missed as background) is the costly error in a complaint workflow.

    python backend/foreign_object_detect/evaluate.py
    python backend/foreign_object_detect/evaluate.py --split val
"""
from __future__ import annotations

import argparse
from pathlib import Path

from config import DATASET_DIR, DEPLOY_WEIGHTS, pick_device


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--weights", type=Path, default=DEPLOY_WEIGHTS)
    ap.add_argument("--data", type=Path, default=DATASET_DIR / "data.yaml")
    ap.add_argument("--split", default="test", choices=["train", "val", "test"])
    ap.add_argument("--imgsz", type=int, default=512)
    ap.add_argument("--batch", type=int, default=10)
    ap.add_argument("--device", default="auto")
    args = ap.parse_args()

    if not args.weights.is_file():
        raise SystemExit(f"Weights not found: {args.weights}")
    if not args.data.is_file():
        raise SystemExit(
            f"data.yaml not found: {args.data}\n"
            f"Prepare the dataset first:\n"
            f"  python backend/foreign_object_detect/dataset_tools/prepare_dataset.py"
        )

    device = pick_device(args.device)
    print(f"weights={args.weights}\ndata={args.data}\nsplit={args.split}  device={device}\n")

    from ultralytics import YOLO

    model = YOLO(str(args.weights))
    metrics = model.val(
        data=str(args.data),
        split=args.split,
        imgsz=args.imgsz,
        batch=args.batch,
        device=device,
        plots=True,
    )

    print("\n" + "=" * 52)
    print(f"RESULTS ({args.split} split)")
    print("=" * 52)
    print(f"mAP@50:     {metrics.box.map50:.4f}")
    print(f"mAP@50-95:  {metrics.box.map:.4f}")
    print(f"Precision:  {metrics.box.mp:.4f}")
    print(f"Recall:     {metrics.box.mr:.4f}")

    # Ultralytics fills classes absent from the split with the overall mAP, so
    # only the ids in ap_class_index carry a real per-class score.
    names = metrics.names
    evaluated = {int(c) for c in metrics.box.ap_class_index}
    maps = metrics.box.maps
    print("\nPer-class:")
    for cid in sorted(names):
        if cid in evaluated and cid < len(maps):
            print(f"  {names[cid]:<12} mAP@50-95 {float(maps[cid]):.4f}")
        else:
            print(f"  {names[cid]:<12} not present in this split")

    print(f"\nConfusion matrix saved under: {metrics.save_dir}")
    print("For complaint handling, check the insect and foreign_object columns: "
          "one predicted as 'safe_food' or 'background' is the expensive mistake.")
    print("The test split holds one image per source photo -- a few dozen -- so "
          "expect the numbers to move by several points between runs.")


if __name__ == "__main__":
    main()
