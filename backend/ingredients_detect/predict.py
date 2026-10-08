"""Run the detector on an image and print the per-class counts.

Ported from the Colab detect_and_count / predict_and_show cells. The notebook
displayed the annotated image inline; outside Jupyter there is nothing to
display into, so the annotated copy is written to disk and its path printed.

    python backend/ingredients_detect/predict.py path/to/photo.jpg
    python backend/ingredients_detect/predict.py photo.jpg --conf 0.15 --save-dir out/
"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from config import DEPLOY_WEIGHTS, ROOT_DIR, pick_device


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("image", type=Path, help="image file to run detection on")
    ap.add_argument("--weights", type=Path, default=DEPLOY_WEIGHTS)
    ap.add_argument("--conf", type=float, default=0.25,
                    help="confidence threshold; lower it to ~0.15 if nothing is found")
    ap.add_argument("--iou", type=float, default=0.45, help="NMS IoU threshold")
    ap.add_argument("--imgsz", type=int, default=768,
                    help="must match the training resolution")
    ap.add_argument("--device", default="auto")
    ap.add_argument("--save-dir", type=Path, default=ROOT_DIR / "runs" / "predictions")
    args = ap.parse_args()

    if not args.image.is_file():
        raise SystemExit(f"Image not found: {args.image}")
    if not args.weights.is_file():
        raise SystemExit(f"Weights not found: {args.weights}")

    device = pick_device(args.device)

    import cv2
    from ultralytics import YOLO

    model = YOLO(str(args.weights))
    results = model.predict(
        source=str(args.image),
        conf=args.conf,
        iou=args.iou,
        imgsz=args.imgsz,
        device=device,
        verbose=False,
    )
    r = results[0]

    if len(r.boxes) == 0:
        print(f"No objects detected at conf={args.conf}. Try a lower --conf.")
        return

    class_ids = r.boxes.cls.cpu().numpy().astype(int)
    confidences = r.boxes.conf.cpu().numpy()
    class_names = [r.names[i] for i in class_ids]

    print("=" * 52)
    print(f"All detections ({len(class_ids)} objects)")
    print("=" * 52)
    for name, c in sorted(zip(class_names, confidences), key=lambda x: -x[1]):
        print(f"  {name:<28} conf={c:.2f}")

    counts = Counter(class_names)
    print("\n" + "=" * 52)
    print("Summary (for the fraud agent)")
    print("=" * 52)
    for name, count in counts.most_common():
        print(f"  {name}: {count}")

    args.save_dir.mkdir(parents=True, exist_ok=True)
    out = args.save_dir / f"{args.image.stem}_detected.jpg"
    cv2.imwrite(str(out), r.plot())
    print(f"\nAnnotated image: {out}")


if __name__ == "__main__":
    main()
