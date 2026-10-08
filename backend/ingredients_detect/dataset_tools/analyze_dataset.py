"""Audit a YOLO dataset before training (ported from the Colab analysis cells).

Combines the three checks the notebook did separately:
  * image/label counts per split
  * box vs polygon annotations, and files mixing both
  * per-class instance counts, flagging zero and under-30 classes

Everything is read-only. Run it after any download or merge:

    python backend/ingredients_detect/dataset_tools/analyze_dataset.py
    python backend/ingredients_detect/dataset_tools/analyze_dataset.py --dataset data/ingredients_merged
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import BASE_DATASET_DIR, IMAGE_EXTS, SPLITS  # noqa: E402


def load_names(dataset: Path) -> list[str]:
    import yaml

    yaml_path = dataset / "data.yaml"
    if not yaml_path.is_file():
        raise SystemExit(f"data.yaml not found: {yaml_path}")
    cfg = yaml.safe_load(yaml_path.read_text())
    names = cfg.get("names")
    if isinstance(names, dict):
        names = [names[k] for k in sorted(names)]
    if not names:
        raise SystemExit(f"{yaml_path}: no 'names' entry")
    return names


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", type=Path, default=BASE_DATASET_DIR)
    ap.add_argument("--min-instances", type=int, default=30,
                    help="warn about classes with fewer than this many boxes")
    ap.add_argument("--show-all", action="store_true",
                    help="list every class, not just the problem ones")
    args = ap.parse_args()

    names = load_names(args.dataset)
    print(f"Dataset: {args.dataset}")
    print(f"Classes declared: {len(names)}\n")

    counts = Counter()
    box_lines = poly_lines = bad_lines = 0
    mixed_files: list[str] = []
    out_of_range: list[str] = []
    out_of_image: list[str] = []
    empty_labels = 0
    totals = {}

    for split in SPLITS:
        img_dir, lbl_dir = args.dataset / split / "images", args.dataset / split / "labels"
        if not img_dir.is_dir():
            continue
        images = [p for p in img_dir.iterdir() if p.suffix.lower() in IMAGE_EXTS]
        labels = list(lbl_dir.glob("*.txt")) if lbl_dir.is_dir() else []
        totals[split] = {"images": len(images), "labels": len(labels), "boxes": 0}

        for lbl in labels:
            has_box = has_poly = False
            text = lbl.read_text().strip()
            if not text:
                empty_labels += 1
                continue
            for line in text.splitlines():
                parts = line.split()
                if not parts:
                    continue
                n = len(parts)
                if n == 5:
                    box_lines += 1
                    has_box = True
                    totals[split]["boxes"] += 1
                elif n >= 7 and n % 2 == 1:
                    poly_lines += 1
                    has_poly = True
                else:
                    bad_lines += 1
                    continue
                try:
                    cid = int(parts[0])
                except ValueError:
                    bad_lines += 1
                    continue
                counts[cid] += 1
                if not 0 <= cid < len(names):
                    out_of_range.append(f"{lbl.name}: class {cid}")

                # Boxes can sit inside 0..1 on every value yet still extend past
                # an edge (cx + w/2 > 1). Roboflow polygon exports do this, so
                # check the corners rather than the four numbers.
                if n == 5:
                    try:
                        cx, cy, bw, bh = (float(v) for v in parts[1:])
                    except ValueError:
                        bad_lines += 1
                        continue
                    if (cx - bw / 2 < -1e-6 or cx + bw / 2 > 1 + 1e-6
                            or cy - bh / 2 < -1e-6 or cy + bh / 2 > 1 + 1e-6
                            or bw <= 0 or bh <= 0):
                        out_of_image.append(f"{lbl.name}: {line.strip()}")
            if has_box and has_poly:
                mixed_files.append(str(lbl))

    print("--- Split sizes")
    for split, t in totals.items():
        flag = "  <-- images and labels differ" if t["images"] != t["labels"] else ""
        print(f"  {split:6s} {t['images']:6d} images  {t['labels']:6d} labels  "
              f"{t['boxes']:7d} boxes{flag}")

    print("\n--- Annotation format")
    print(f"  box lines:       {box_lines}")
    print(f"  polygon lines:   {poly_lines}")
    print(f"  malformed lines: {bad_lines}")
    print(f"  empty label files: {empty_labels}")
    print(f"  files mixing box+polygon: {len(mixed_files)}")
    if mixed_files[:5]:
        print(f"    e.g. {mixed_files[:3]}")
    if poly_lines:
        print("  -> run fix_labels.py to convert polygons to boxes before training")
    if out_of_range:
        print(f"\n  !! {len(out_of_range)} annotation(s) with a class id outside "
              f"0..{len(names)-1}, e.g. {out_of_range[:3]}")
    if out_of_image:
        print(f"\n  !! {len(out_of_image)} box(es) extend outside the image "
              f"- the merged-dataset audit rejects these:")
        for b in out_of_image[:5]:
            print(f"       {b}")
        print("     -> run fix_labels.py, which clips them to the image edge")

    zero = [i for i in range(len(names)) if counts.get(i, 0) == 0]
    low = [i for i in range(len(names)) if 0 < counts.get(i, 0) < args.min_instances]

    print(f"\n--- Class balance  ({'all classes' if args.show_all else 'problems only'})")
    print(f"{'Class':<30}{'instances':>10}")
    print("-" * 42)
    for cid in range(len(names)):
        c = counts.get(cid, 0)
        if not args.show_all and c >= args.min_instances:
            continue
        marker = "  ZERO" if c == 0 else f"  <{args.min_instances}"
        print(f"{names[cid]:<30}{c:>10}{marker}")

    print(f"\nclasses with ZERO instances:          {len(zero)}")
    print(f"classes with <{args.min_instances} instances:            {len(low)}")
    print(f"classes with >={args.min_instances} instances:           "
          f"{len(names) - len(zero) - len(low)}")
    if zero:
        print(f"\nZero-instance classes still occupy an id and will drag mAP down.\n"
              f"  {', '.join(names[i] for i in zero[:15])}"
              f"{' ...' if len(zero) > 15 else ''}")


if __name__ == "__main__":
    main()
