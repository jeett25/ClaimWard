"""Train the ingredient detector (ported from the Colab notebook, v2 recipe).

Hyperparameters are exactly the ones that produced the current best.pt --
YOLOv11s @ 768px, 250 epochs, patience 50, the same augmentation values. Only
the machine-specific parts changed:

  * paths come from config.py instead of /content/...
  * device is auto-detected instead of a hardcoded device=0
  * the dataset is validated before training starts, so a bad label fails in
    seconds rather than hours in
  * --resume restarts an interrupted run from its last checkpoint

Examples
--------
    python backend/ingredients_detect/train.py                    # merged 121-class set
    python backend/ingredients_detect/train.py --data data/ingredients_detect/data.yaml
    python backend/ingredients_detect/train.py --resume           # continue a dead run
    python backend/ingredients_detect/train.py --deploy           # copy best.pt to the app
"""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from config import (
    DEPLOY_WEIGHTS,
    MERGED_DATASET_DIR,
    RUNS_DIR,
    describe_device,
    ensure_gpu,
    is_cuda,
    pick_device,
    preflight_dataset,
)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=MERGED_DATASET_DIR / "data.yaml")
    ap.add_argument("--weights", default=None,
                    help="starting checkpoint (default: COCO-pretrained yolo11s.pt). "
                         "With --deploy-only this is the file to publish.")
    ap.add_argument("--epochs", type=int, default=250)
    ap.add_argument("--patience", type=int, default=50)
    ap.add_argument("--imgsz", type=int, default=768)
    ap.add_argument("--batch", type=int, default=10,
                    help="10 suited a 15GB T4; use -1 to let Ultralytics auto-size")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--device", default="auto", help="auto | cpu | mps | 0 | 0,1")
    ap.add_argument("--name", default="yolov11s_food_v2")
    ap.add_argument("--project", type=Path, default=RUNS_DIR)
    ap.add_argument("--save-period", type=int, default=20,
                    help="checkpoint every N epochs, so a crash loses at most N")
    ap.add_argument("--resume", action="store_true",
                    help="resume the run named by --name from its last.pt")
    ap.add_argument("--deploy", action="store_true",
                    help="after training, copy the resulting best.pt over the weights "
                         "the app loads")
    ap.add_argument("--deploy-only", action="store_true",
                    help="copy an already-trained best.pt to the app and exit, "
                         "WITHOUT training. Takes --weights, or --name's run folder.")
    ap.add_argument("--skip-check", action="store_true",
                    help="skip dataset validation (not advised before a long run)")
    ap.add_argument("--lr0", type=float, default=0.01,
                    help="initial learning rate; use ~0.001 when fine-tuning")
    ap.add_argument("--optimizer", default="auto",
                    help="auto | SGD | AdamW. NOTE: 'auto' makes Ultralytics pick the "
                         "optimizer AND override lr0, so name one to control the rate")
    ap.add_argument("--mosaic", type=float, default=1.0,
                    help="mosaic augmentation strength; 0 disables it")
    ap.add_argument("--mixup", type=float, default=0.15)
    ap.add_argument("--close-mosaic", type=int, default=15,
                    help="disable mosaic for the final N epochs")
    ap.add_argument("--finetune", action="store_true",
                    help="short clean-image polish of an existing model: turns mosaic "
                         "and mixup off and drops lr0, for use with --weights best.pt")
    ap.add_argument("--allow-cpu", action="store_true",
                    help="permit training without a GPU (takes days - rarely what you want)")
    args = ap.parse_args()

    if args.deploy_only:
        # Just publish weights that already exist - no GPU, no training.
        # Only an explicitly given --weights is used here. Defaulting it to
        # yolo11s.pt once meant deploy-only happily published the COCO base
        # model, because Ultralytics leaves a copy of it in the project root
        # after training.
        source = Path(args.weights) if args.weights else (
            args.project / args.name / "weights" / "best.pt")
        if not source.is_file():
            raise SystemExit(
                f"No trained weights found to deploy: {source}\n\n"
                f"Pass the file explicitly:\n"
                f"  --deploy-only --weights runs/.../weights/best.pt"
            )
        DEPLOY_WEIGHTS.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, DEPLOY_WEIGHTS)
        size = DEPLOY_WEIGHTS.stat().st_size / 1024 ** 2
        print(f"Deployed {source}\n      -> {DEPLOY_WEIGHTS}  ({size:.1f} MB)")

        # Print what was actually published. Deploying the wrong checkpoint is
        # otherwise invisible until the app returns nonsense classes.
        try:
            import torch

            ckpt = torch.load(DEPLOY_WEIGHTS, map_location="cpu", weights_only=False)
            names = (ckpt.get("model") and getattr(ckpt["model"], "names", None)) or {}
            if names:
                preview = ", ".join(list(names.values())[:6])
                print(f"Classes: {len(names)}  ({preview}"
                      f"{', ...' if len(names) > 6 else ''})")
                if len(names) == 80:
                    print("\nWARNING: 80 classes is the COCO pretrained model, not a "
                          "model you trained. Deploy the run's best.pt instead.")
        except Exception:  # noqa: BLE001 - the copy already succeeded
            pass

        print("\nThe app will use these weights the next time it starts.")
        return

    device = pick_device(args.device)
    ensure_gpu(device, args.allow_cpu)

    if args.finetune:
        # 'auto' silently discards lr0 and picks its own optimizer, which turned a
        # fine-tune into a different training regime than the run it continues.
        # Name the optimizer so the low rate is actually applied.
        if args.optimizer == "auto":
            args.optimizer = "SGD"
        # Early stopping often ends a run before close_mosaic kicks in, so the
        # model never gets its mosaic-free epochs on clean images. This mode
        # supplies them directly, starting from already-trained weights.
        args.mosaic = 0.0
        args.mixup = 0.0
        args.close_mosaic = 0
        if args.lr0 == 0.01:
            args.lr0 = 0.001
        print(f"Fine-tune mode: mosaic/mixup off, optimizer={args.optimizer}, "
              f"lr0={args.lr0}, epochs={args.epochs}")

    if not args.skip_check:
        print(f"Validating dataset: {args.data}")
        report = preflight_dataset(args.data)
        print(f"  classes: {report['classes']}")
        for split, s in report["splits"].items():
            note = (f"  ({s['images_without_label']} images have no label file)"
                    if s["images_without_label"] else "")
            print(f"  {split:5s} {s['images']:6d} images  {s['boxes']:7d} boxes{note}")
        print("  dataset OK\n")

    print(f"device:  {describe_device(device)}")
    print(f"weights={args.weights or 'yolo11s.pt'}  imgsz={args.imgsz}  batch={args.batch}  "
          f"workers={args.workers}  amp={is_cuda(device)}")
    from ultralytics import YOLO

    run_dir = args.project / args.name
    if args.resume:
        last = run_dir / "weights" / "last.pt"
        if not last.is_file():
            raise SystemExit(f"Nothing to resume: {last} not found")
        print(f"Resuming from {last}")
        model = YOLO(str(last))
    else:
        model = YOLO(args.weights or "yolo11s.pt")

    model.train(
        data=str(args.data),
        epochs=args.epochs,
        patience=args.patience,
        imgsz=args.imgsz,
        batch=args.batch,
        device=device,
        workers=args.workers,
        optimizer=args.optimizer,
        lr0=args.lr0,
        cos_lr=True,
        close_mosaic=args.close_mosaic,
        amp=is_cuda(device),   # mixed precision is a CUDA feature
        seed=42,

        # ─── Augmentation (unchanged from the v2 notebook run) ───
        hsv_h=0.015, hsv_s=0.7, hsv_v=0.4,
        degrees=10.0, translate=0.1, scale=0.5,
        fliplr=0.5, flipud=0.0,
        mosaic=args.mosaic, mixup=args.mixup, erasing=0.4,
        # Ultralytics only applies copy_paste to segmentation labels, so on this
        # box-only dataset it is a no-op. Kept to match the original run.
        copy_paste=0.1,

        project=str(args.project),
        name=args.name,
        exist_ok=True,
        save=True,
        save_period=args.save_period,
        plots=True,
        resume=args.resume,
    )

    best = run_dir / "weights" / "best.pt"
    print("\n" + "=" * 52)
    print("TRAINING COMPLETE")
    print("=" * 52)
    print(f"Best weights: {best}")
    print(f"Plots:        {run_dir}  (results.png, confusion_matrix.png)")

    if args.deploy:
        if best.is_file():
            shutil.copy2(best, DEPLOY_WEIGHTS)
            print(f"Deployed -> {DEPLOY_WEIGHTS}")
        else:
            print(f"WARNING: --deploy requested but {best} is missing")
    else:
        print(f"\nTo use these weights in the app:\n  cp {best} {DEPLOY_WEIGHTS}")

    print(f"\nEvaluate on the test split:\n"
          f"  python backend/ingredients_detect/evaluate.py "
          f"--weights {best} --data {args.data}")


if __name__ == "__main__":
    main()
