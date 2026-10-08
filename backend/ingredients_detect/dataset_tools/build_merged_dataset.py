"""Build the merged ingredient dataset: our Roboflow boxes + imported FoodSeg103 classes.

Our 53 original classes keep ids 0-52 untouched and the FoodSeg103 imports are
appended as 53+. Because nothing is renumbered, the original label files are
copied verbatim -- no rewriting, so there is no way to corrupt existing
annotations.

Order of operations:
    1. foodseg_to_yolo.py   -> writes FoodSeg boxes into the merged tree
    2. this script          -> copies the base dataset in and writes data.yaml

    python backend/ingredients_detect/dataset_tools/build_merged_dataset.py
    python backend/ingredients_detect/dataset_tools/build_merged_dataset.py --dry-run
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import (  # noqa: E402
    BASE_DATASET_DIR,
    CLASS_MAPPING_PATH,
    IMAGE_EXTS,
    MERGED_DATASET_DIR,
    SPLITS,
)


def copy_base_split(base_dir: Path, out_dir: Path, split: str, dry_run: bool) -> tuple[int, int]:
    """Copy one split of the original dataset across unchanged."""
    src_img, src_lbl = base_dir / split / "images", base_dir / split / "labels"
    if not src_img.is_dir():
        return 0, 0

    dst_img, dst_lbl = out_dir / split / "images", out_dir / split / "labels"
    if not dry_run:
        dst_img.mkdir(parents=True, exist_ok=True)
        dst_lbl.mkdir(parents=True, exist_ok=True)

    images = labels = 0
    for p in sorted(src_img.iterdir()):
        if p.suffix.lower() not in IMAGE_EXTS:
            continue
        images += 1
        lbl = src_lbl / f"{p.stem}.txt"
        if not dry_run:
            shutil.copy2(p, dst_img / p.name)
            if lbl.is_file():
                shutil.copy2(lbl, dst_lbl / lbl.name)
        if lbl.is_file():
            labels += 1
    return images, labels


def audit(out_dir: Path, n_classes: int) -> dict:
    """Sanity-check the merged tree: ids in range, labels present, boxes normalised."""
    report = {}
    for split in SPLITS:
        img_dir, lbl_dir = out_dir / split / "images", out_dir / split / "labels"
        if not img_dir.is_dir():
            continue
        imgs = [p for p in img_dir.iterdir() if p.suffix.lower() in IMAGE_EXTS]
        problems: list[str] = []
        empty = orphan = boxes = 0
        from_base = from_foodseg = 0

        for p in imgs:
            if p.name.startswith("foodseg_"):
                from_foodseg += 1
            else:
                from_base += 1
            lbl = lbl_dir / f"{p.stem}.txt"
            if not lbl.is_file():
                orphan += 1
                continue
            text = lbl.read_text().strip()
            if not text:
                empty += 1
                continue
            for n, line in enumerate(text.splitlines(), 1):
                parts = line.split()
                if len(parts) != 5:
                    problems.append(f"{lbl.name}:{n} has {len(parts)} values")
                    continue
                try:
                    cid = int(parts[0])
                    vals = [float(v) for v in parts[1:]]
                except ValueError:
                    problems.append(f"{lbl.name}:{n} non-numeric")
                    continue
                boxes += 1
                if not 0 <= cid < n_classes:
                    problems.append(f"{lbl.name}:{n} class {cid} outside 0..{n_classes-1}")
                cx, cy, bw, bh = vals
                # Check the corners: every value can sit inside 0..1 while the
                # box still extends past an edge (cx + w/2 > 1).
                if (bw <= 0 or bh <= 0
                        or cx - bw / 2 < -1e-6 or cx + bw / 2 > 1 + 1e-6
                        or cy - bh / 2 < -1e-6 or cy + bh / 2 > 1 + 1e-6):
                    problems.append(f"{lbl.name}:{n} box extends outside the image")

        report[split] = {
            "images": len(imgs), "from_base": from_base, "from_foodseg": from_foodseg,
            "boxes": boxes, "empty_labels": empty, "images_without_label": orphan,
            "problems": problems[:10], "problem_count": len(problems),
        }
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-dir", type=Path, default=BASE_DATASET_DIR,
                    help="original Roboflow ingredient dataset")
    ap.add_argument("--out-dir", type=Path, default=MERGED_DATASET_DIR)
    ap.add_argument("--mapping", type=Path, default=CLASS_MAPPING_PATH)
    ap.add_argument("--skip-base", action="store_true",
                    help="don't copy the original dataset (FoodSeg data only)")
    ap.add_argument("--dry-run", action="store_true",
                    help="report what would be copied without writing")
    args = ap.parse_args()

    cfg = json.loads(args.mapping.read_text())
    names = cfg["merged_names"]
    n_classes = len(names)

    if not args.skip_base:
        if not args.base_dir.is_dir():
            raise SystemExit(
                f"Base dataset not found: {args.base_dir}\n"
                f"Download it first:\n"
                f"  python backend/ingredients_detect/dataset_tools/download_roboflow.py"
            )
        print(f"Copying base dataset from {args.base_dir}")
        for split in SPLITS:
            i, l = copy_base_split(args.base_dir, args.out_dir, split, args.dry_run)
            if i:
                verb = "would copy" if args.dry_run else "copied"
                print(f"  {split:6s} {verb} {i:5d} images, {l:5d} labels")

    if args.dry_run:
        print("\nDry run - no data.yaml written, nothing copied.")
        return

    # No 'path:' key on purpose. Ultralytics resolves a *relative* path against
    # its global settings['datasets_dir'], NOT against this file -- so 'path: .'
    # silently points at the wrong folder on every machine. With the key absent
    # it falls back to this yaml's own directory, which is what makes the
    # dataset portable.
    lines = [
        "# Merged ingredient dataset (generated by build_merged_dataset.py).",
        f"#   ids 0-{cfg['base_classes'] - 1}: original Roboflow classes (unchanged)",
        f"#   ids {cfg['base_classes']}-{n_classes - 1}: imported from FoodSeg103",
        "# Split paths are relative to THIS FILE (no 'path:' key -- see above).",
        "",
        "train: train/images",
        "val: valid/images",
    ]
    if (args.out_dir / "test" / "images").is_dir():
        lines.append("test: test/images")
    lines += ["", f"nc: {n_classes}", "names:"]
    lines += [f"  - {n}" for n in names]

    args.out_dir.mkdir(parents=True, exist_ok=True)
    yaml_path = args.out_dir / "data.yaml"
    yaml_path.write_text("\n".join(lines) + "\n")
    print(f"\nWrote {yaml_path}  ({n_classes} classes)")

    print("\nAuditing merged dataset...")
    report = audit(args.out_dir, n_classes)
    ok = True
    for split, r in report.items():
        print(f"  {split:6s} {r['images']:6d} images "
              f"(base {r['from_base']}, foodseg {r['from_foodseg']})  "
              f"{r['boxes']:7d} boxes  empty={r['empty_labels']}  "
              f"no_label={r['images_without_label']}")
        if r["problem_count"]:
            ok = False
            print(f"    !! {r['problem_count']} problem(s): {r['problems'][:3]}")

    if not report:
        print("  nothing found - run foodseg_to_yolo.py first")
        return

    print("\nAudit:", "PASSED" if ok else "FAILED - fix the issues above")
    if ok:
        print("\nNext:\n"
              "  python backend/ingredients_detect/dataset_tools/analyze_dataset.py "
              "--dataset data/ingredients_merged\n"
              "  python backend/ingredients_detect/train.py")


if __name__ == "__main__":
    main()
