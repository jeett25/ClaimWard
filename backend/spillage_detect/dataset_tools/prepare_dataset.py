"""Re-split the spillage dataset into usable train/valid/test proportions.

The Roboflow export is 627/36/17, so the validation and test sets are far too
small -- with 17 test images a single bad prediction moves mAP by ~6%, which
makes the number meaningless. This pools all 680 images and re-splits 80/10/10.

The split is *stratified* on which classes appear in each image (neat only,
spill only, or both), so every split keeps a representative mix instead of
leaving, say, all the both-class images in train. It is seeded, so every machine
that runs this produces exactly the same split.

It also fixes the exported data.yaml: Roboflow writes `train: ../train/images`,
which resolves one level above the dataset and points at nothing. The generated
file uses `path: .` with paths relative to itself.

    python backend/spillage_detect/dataset_tools/prepare_dataset.py --dry-run
    python backend/spillage_detect/dataset_tools/prepare_dataset.py
"""
from __future__ import annotations

import argparse
import random
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import CLASS_NAMES, DATASET_DIR, IMAGE_EXTS, RAW_DATASET_DIR, SPLITS  # noqa: E402


def collect_images(raw_dir: Path) -> list[tuple[Path, Path | None]]:
    """Gather (image, label) pairs from every split of the raw export."""
    pairs = []
    for split in SPLITS:
        img_dir, lbl_dir = raw_dir / split / "images", raw_dir / split / "labels"
        if not img_dir.is_dir():
            continue
        for p in sorted(img_dir.iterdir()):
            if p.suffix.lower() not in IMAGE_EXTS:
                continue
            lbl = lbl_dir / f"{p.stem}.txt"
            pairs.append((p, lbl if lbl.is_file() else None))
    return pairs


def stratum_of(label: Path | None) -> str:
    """Group key: which classes this image contains."""
    if label is None:
        return "nolabel"
    ids = set()
    for line in label.read_text().splitlines():
        parts = line.split()
        if len(parts) == 5:
            ids.add(parts[0])
    if not ids:
        return "empty"
    return ",".join(sorted(ids))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw-dir", type=Path, default=RAW_DATASET_DIR)
    ap.add_argument("--out-dir", type=Path, default=DATASET_DIR)
    ap.add_argument("--train-frac", type=float, default=0.8)
    ap.add_argument("--valid-frac", type=float, default=0.1)
    ap.add_argument("--seed", type=int, default=42,
                    help="same seed gives the same split on every machine")
    ap.add_argument("--dry-run", action="store_true",
                    help="report the split without copying anything")
    args = ap.parse_args()

    if not args.raw_dir.is_dir():
        raise SystemExit(f"Raw dataset not found: {args.raw_dir}")
    if args.train_frac + args.valid_frac >= 1.0:
        raise SystemExit("--train-frac + --valid-frac must leave room for test")

    pairs = collect_images(args.raw_dir)
    if not pairs:
        raise SystemExit(f"No images found under {args.raw_dir}")
    print(f"Found {len(pairs)} images in {args.raw_dir}")

    missing = [p.name for p, l in pairs if l is None]
    if missing:
        print(f"WARNING: {len(missing)} image(s) have no label file, e.g. {missing[:3]}")

    # Group by class-presence, then split each group by the same ratios so every
    # split sees the same mix.
    groups: dict[str, list] = defaultdict(list)
    for img, lbl in pairs:
        groups[stratum_of(lbl)].append((img, lbl))

    rng = random.Random(args.seed)
    assignment: dict[str, list] = {"train": [], "valid": [], "test": []}
    for key in sorted(groups):
        items = sorted(groups[key], key=lambda t: t[0].name)
        rng.shuffle(items)
        n = len(items)
        n_train = int(round(n * args.train_frac))
        n_valid = int(round(n * args.valid_frac))
        # guarantee at least one image per split when the group is big enough
        if n >= 3:
            n_train = min(max(n_train, 1), n - 2)
            n_valid = min(max(n_valid, 1), n - n_train - 1)
        assignment["train"] += items[:n_train]
        assignment["valid"] += items[n_train:n_train + n_valid]
        assignment["test"] += items[n_train + n_valid:]
        print(f"  stratum {key:8s} {n:4d} images -> "
              f"{n_train} train / {n_valid} valid / {n - n_train - n_valid} test")

    print("\nResulting split:")
    for split in ("train", "valid", "test"):
        counts = Counter()
        for _, lbl in assignment[split]:
            if lbl:
                for line in lbl.read_text().splitlines():
                    parts = line.split()
                    if len(parts) == 5:
                        counts[int(parts[0])] += 1
        by_name = {CLASS_NAMES[c] if c < len(CLASS_NAMES) else c: n
                   for c, n in sorted(counts.items())}
        print(f"  {split:6s} {len(assignment[split]):4d} images  boxes={by_name}")

    if args.dry_run:
        print("\nDry run - nothing written.")
        return

    if args.out_dir.exists():
        shutil.rmtree(args.out_dir)
    for split in ("train", "valid", "test"):
        (args.out_dir / split / "images").mkdir(parents=True)
        (args.out_dir / split / "labels").mkdir(parents=True)
        for img, lbl in assignment[split]:
            shutil.copy2(img, args.out_dir / split / "images" / img.name)
            if lbl:
                shutil.copy2(lbl, args.out_dir / split / "labels" / lbl.name)

    # No 'path:' key on purpose. Ultralytics resolves a *relative* path against
    # its global settings['datasets_dir'], NOT against this file -- so 'path: .'
    # silently points at the wrong folder. With the key absent it falls back to
    # this yaml's own directory, which is what makes the dataset portable.
    yaml_lines = [
        "# Spillage dataset, re-split by prepare_dataset.py.",
        f"# Stratified {args.train_frac:.0%}/{args.valid_frac:.0%}/"
        f"{1 - args.train_frac - args.valid_frac:.0%} with seed {args.seed}.",
        "# Split paths are relative to THIS FILE (no 'path:' key -- see above).",
        "",
        "train: train/images",
        "val: valid/images",
        "test: test/images",
        "",
        f"nc: {len(CLASS_NAMES)}",
        "names:",
    ] + [f"  - {n}" for n in CLASS_NAMES]
    (args.out_dir / "data.yaml").write_text("\n".join(yaml_lines) + "\n")

    print(f"\nWrote {args.out_dir / 'data.yaml'}")
    print("\nNext:\n  python backend/spillage_detect/train.py")


if __name__ == "__main__":
    main()
