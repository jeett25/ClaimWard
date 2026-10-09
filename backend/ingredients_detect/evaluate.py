"""Evaluate trained weights on a dataset split (ported from the Colab val cell).

Prints overall mAP/precision/recall plus the per-class mAP@50 table, sorted
worst-first so the classes that need more data are obvious.

    python backend/ingredients_detect/evaluate.py                     # merged set, test split
    python backend/ingredients_detect/evaluate.py --split val
    python backend/ingredients_detect/evaluate.py --weights runs/ingredients/<run>/weights/best.pt
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from config import CLASS_MAPPING_PATH, DEPLOY_WEIGHTS, MERGED_DATASET_DIR, pick_device


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--weights", type=Path, default=DEPLOY_WEIGHTS)
    ap.add_argument("--data", type=Path, default=MERGED_DATASET_DIR / "data.yaml")
    ap.add_argument("--split", default="test", choices=["train", "val", "test"])
    ap.add_argument("--imgsz", type=int, default=768)
    ap.add_argument("--batch", type=int, default=10)
    ap.add_argument("--device", default="auto")
    ap.add_argument("--sort", default="worst", choices=["worst", "best", "name"],
                    help="ordering of the per-class table")
    args = ap.parse_args()

    if not args.weights.is_file():
        raise SystemExit(f"Weights not found: {args.weights}")
    if not args.data.is_file():
        raise SystemExit(f"data.yaml not found: {args.data}")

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

    # metrics.box.maps is indexed by class id, but Ultralytics fills classes that
    # never appear in this split with the *overall* mAP. Reporting those would
    # invent a per-class score for classes that were never evaluated, so only
    # the ids in ap_class_index are real.
    names = metrics.names
    evaluated = {int(c) for c in metrics.box.ap_class_index}
    maps = metrics.box.maps
    rows = [
        (cid, names[cid], float(maps[cid]))
        for cid in sorted(names)
        if cid in evaluated and cid < len(maps)
    ]
    absent = [names[cid] for cid in sorted(names) if cid not in evaluated]

    if args.sort == "worst":
        rows.sort(key=lambda r: r[2])
    elif args.sort == "best":
        rows.sort(key=lambda r: -r[2])
    else:
        rows.sort(key=lambda r: r[1].lower())

    # Split the score by where the class came from. Our Roboflow classes have
    # hand-drawn boxes; the FoodSeg imports have boxes derived from segmentation
    # masks, which are looser. Averaging them hides which group is the problem.
    base_count = None
    if CLASS_MAPPING_PATH.is_file():
        try:
            base_count = json.loads(CLASS_MAPPING_PATH.read_text())["base_classes"]
        except (json.JSONDecodeError, KeyError):
            base_count = None

    def origin(cid: int) -> str:
        if base_count is None:
            return ""
        return "base" if cid < base_count else "foodseg"

    print(f"\nPer-class mAP@50-95 ({len(rows)} classes evaluated, {args.sort} first):")
    for cid, name, score in rows:
        flag = "   <-- weak" if score < 0.20 else ""
        tag = f"  [{origin(cid):7s}]" if base_count is not None else ""
        print(f"  {name:<28}{tag} {score:.4f}{flag}")

    if base_count is not None:
        base = [s for cid, _, s in rows if cid < base_count]
        imported = [s for cid, _, s in rows if cid >= base_count]
        print("\n" + "=" * 52)
        print("BY ORIGIN")
        print("=" * 52)
        if base:
            weak = sum(1 for s in base if s < 0.20)
            print(f"  original Roboflow classes  n={len(base):3d}  "
                  f"mean mAP50-95 {sum(base)/len(base):.4f}   ({weak} below 0.20)")
        if imported:
            weak = sum(1 for s in imported if s < 0.20)
            print(f"  imported FoodSeg classes   n={len(imported):3d}  "
                  f"mean mAP50-95 {sum(imported)/len(imported):.4f}   ({weak} below 0.20)")
        if base and imported:
            gap = sum(base)/len(base) - sum(imported)/len(imported)
            print(f"\n  gap: {gap:+.4f}  "
                  f"({'imports are dragging the average down' if gap > 0.05 else 'both groups behave similarly'})")

    weak = [n for _, n, s in rows if s < 0.20]
    if weak:
        print(f"\n{len(weak)} class(es) below 0.20 mAP - usually too few training "
              f"instances. Check analyze_dataset.py for their counts.")

    if absent:
        print(f"\n{len(absent)} class(es) have no instances in the '{args.split}' "
              f"split and were NOT evaluated:")
        print(f"  {', '.join(absent[:20])}{' ...' if len(absent) > 20 else ''}")


if __name__ == "__main__":
    main()
