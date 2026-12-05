"""Run the foreign-object detector on an image and print the verdict.

    python backend/foreign_object_detect/predict.py path/to/photo.jpg
    python backend/foreign_object_detect/predict.py photo.jpg --conf 0.15
"""
from __future__ import annotations

import argparse
from pathlib import Path

from config import DEPLOY_WEIGHTS, ROOT_DIR, pick_device
from foreign_core import load_model, render_annotated, run_inference, summarise


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("image", type=Path, help="image file to run detection on")
    ap.add_argument("--weights", type=Path, default=DEPLOY_WEIGHTS)
    ap.add_argument("--conf", type=float, default=0.25,
                    help="confidence threshold; lower it to ~0.15 if nothing is found")
    ap.add_argument("--iou", type=float, default=0.45, help="NMS IoU threshold")
    ap.add_argument("--imgsz", type=int, default=512,
                    help="must match the training resolution")
    ap.add_argument("--device", default="auto")
    ap.add_argument("--save-dir", type=Path, default=ROOT_DIR / "runs" / "foreign_predictions")
    args = ap.parse_args()

    if not args.image.is_file():
        raise SystemExit(f"Image not found: {args.image}")
    if not args.weights.is_file():
        raise SystemExit(
            f"Weights not found: {args.weights}\n"
            f"Train the model first:\n  python backend/foreign_object_detect/train.py"
        )

    # pick_device is resolved here so the message below reflects the real device;
    # foreign_core lets Ultralytics choose on its own.
    print(f"device={pick_device(args.device)}  weights={args.weights}")

    from PIL import Image
    import cv2

    model = load_model(args.weights)
    image = Image.open(args.image)
    raw, detections, original_bgr = run_inference(
        model, image, conf=args.conf, iou=args.iou, imgsz=args.imgsz
    )

    summary = summarise(detections)

    print("\n" + "=" * 52)
    print(f"VERDICT: {summary['verdict']}")
    print("=" * 52)
    print(f"  insect regions:         {summary['insect_regions']}")
    print(f"  foreign-object regions: {summary['foreign_object_regions']}  "
          f"(top contaminant confidence {summary['contaminant_confidence']:.2f})")
    print(f"  safe-food regions:      {summary['safe_regions']}  "
          f"(top confidence {summary['safe_confidence']:.2f})")

    if not detections:
        print(f"\nNothing detected at conf={args.conf}. Try a lower --conf.")
        return

    print("\nAll detections:")
    for d in sorted(detections, key=lambda x: -x["confidence"]):
        print(f"  {d['class']:<10} conf={d['confidence']:.2f}")

    args.save_dir.mkdir(parents=True, exist_ok=True)
    out = args.save_dir / f"{args.image.stem}_foreign.jpg"
    annotated_rgb = render_annotated(raw, original_bgr, None)
    cv2.imwrite(str(out), cv2.cvtColor(annotated_rgb, cv2.COLOR_RGB2BGR))
    print(f"\nAnnotated image: {out}")


if __name__ == "__main__":
    main()
