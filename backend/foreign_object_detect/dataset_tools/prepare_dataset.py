"""Re-split the augmented Roboflow export without leaking augmented copies.

The export is augmented: Roboflow writes several copies of every training photo
(flipped, rotated, recoloured...) named `<photo>_jpg.rf.<hash>.jpg`. Pooling and
re-splitting those files one by one -- what spillage's prepare_dataset.py does
-- would put a photo in train and its flipped copy in test, and the test score
would then measure memory instead of detection.

So this groups files by the photo they came from (the name before `.rf.`) and
splits whole *photos* 80/10/10:

  * train keeps every copy of its photos -- that is what the augmentation is for
  * valid and test keep ONE image per photo, preferring one that sat in
    Roboflow's own valid/test split (Roboflow only augments train, so those are
    untouched originals)

The split is stratified on which classes each photo contains and seeded, so
every machine produces exactly the same split.

Class ids are kept exactly as the export has them. Roboflow sorts names
alphabetically, so the order is read from the export's data.yaml rather than
assumed; only the *set* of names is checked against config.CLASS_NAMES.

    python backend/foreign_object_detect/dataset_tools/prepare_dataset.py --dry-run
    python backend/foreign_object_detect/dataset_tools/prepare_dataset.py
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


def read_class_names(raw_dir: Path) -> list[str]:
    """Class names in id order, from the export's own data.yaml."""
    import yaml

    yaml_path = raw_dir / "data.yaml"
    if not yaml_path.is_file():
        raise SystemExit(f"data.yaml not found in the export: {yaml_path}")
    names = yaml.safe_load(yaml_path.read_text()).get("names")
    if isinstance(names, dict):  # ultralytics also accepts {id: name}
        names = [names[k] for k in sorted(names)]
    if not names:
        raise SystemExit(f"{yaml_path}: no 'names' entry")

    if set(names) != set(CLASS_NAMES):
        raise SystemExit(
            f"{yaml_path} lists classes {names},\n"
            f"but the app expects exactly {sorted(CLASS_NAMES)}.\n"
            f"Rename the classes in Roboflow and re-export, or update "
            f"CLASS_NAMES in config.py and the names in foreign_core.py together."
        )
    return list(names)


def source_photo(image: Path) -> str:
    """The photo an export file came from: `IMG_12_jpg.rf.ab12.jpg` -> `IMG_12_jpg`."""
    stem = image.stem
    return stem.split(".rf.")[0] if ".rf." in stem else stem


def collect_images(raw_dir: Path) -> list[tuple[Path, Path | None, str]]:
    """Gather (image, label, export split) triples from every split."""
    items = []
    for split in SPLITS:
        img_dir, lbl_dir = raw_dir / split / "images", raw_dir / split / "labels"
        if not img_dir.is_dir():
            continue
        for p in sorted(img_dir.iterdir()):
            if p.suffix.lower() not in IMAGE_EXTS:
                continue
            lbl = lbl_dir / f"{p.stem}.txt"
            items.append((p, lbl if lbl.is_file() else None, split))
    return items


def class_ids(label: Path | None) -> set[int]:
    if label is None:
        return set()
    ids = set()
    for line in label.read_text().splitlines():
        parts = line.split()
        if len(parts) == 5:
            ids.add(int(parts[0]))
    return ids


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

    names = read_class_names(args.raw_dir)
    items = collect_images(args.raw_dir)
    if not items:
        raise SystemExit(f"No images found under {args.raw_dir}")

    missing = [p.name for p, lbl, _ in items if lbl is None]
    if missing:
        print(f"WARNING: {len(missing)} image(s) have no label file, e.g. {missing[:3]}")

    # ─── Group files by the photo they were augmented from ───
    photos: dict[str, list] = defaultdict(list)
    for item in items:
        photos[source_photo(item[0])].append(item)
    print(f"Found {len(items)} images from {len(photos)} source photos in {args.raw_dir}")
    print(f"Classes (id order from the export): {names}")

    # A photo in more than one export split would mean Roboflow split after
    # augmenting -- the leak this script exists to prevent. Report it loudly;
    # grouping below still keeps every copy together.
    mixed = [k for k, v in photos.items() if len({s for _, _, s in v}) > 1]
    if mixed:
        print(f"WARNING: {len(mixed)} photo(s) have copies in more than one export "
              f"split, e.g. {mixed[:3]}. They are kept together here.")

    # Stratify on which classes a photo contains (union over its copies: a crop
    # augmentation can cut a box off one copy but not the others).
    strata: dict[str, list[str]] = defaultdict(list)
    for key, copies in photos.items():
        ids = set().union(*(class_ids(lbl) for _, lbl, _ in copies))
        strata[",".join(names[i] for i in sorted(ids) if i < len(names)) or "empty"].append(key)

    rng = random.Random(args.seed)
    assignment: dict[str, list[str]] = {"train": [], "valid": [], "test": []}
    for stratum in sorted(strata):
        keys = sorted(strata[stratum])
        rng.shuffle(keys)
        n = len(keys)
        n_train = int(round(n * args.train_frac))
        n_valid = int(round(n * args.valid_frac))
        # guarantee at least one photo per split when the group is big enough
        if n >= 3:
            n_train = min(max(n_train, 1), n - 2)
            n_valid = min(max(n_valid, 1), n - n_train - 1)
        assignment["train"] += keys[:n_train]
        assignment["valid"] += keys[n_train:n_train + n_valid]
        assignment["test"] += keys[n_train + n_valid:]
        print(f"  {stratum:32s} {n:4d} photos -> "
              f"{n_train} train / {n_valid} valid / {n - n_train - n_valid} test")

    # ─── Pick the files each split gets ───
    files: dict[str, list] = {}
    possibly_augmented = 0
    for split, keys in assignment.items():
        chosen = []
        for key in keys:
            copies = sorted(photos[key], key=lambda t: t[0].name)
            if split == "train":
                chosen += copies
                continue
            originals = [c for c in copies if c[2] != "train"]
            if not originals:
                possibly_augmented += 1
            chosen.append((originals or copies)[0])
        files[split] = chosen

    print("\nResulting split:")
    for split in ("train", "valid", "test"):
        counts = Counter()
        for _, lbl, _ in files[split]:
            if lbl:
                for line in lbl.read_text().splitlines():
                    parts = line.split()
                    if len(parts) == 5:
                        counts[int(parts[0])] += 1
        by_name = {names[c] if c < len(names) else c: n for c, n in sorted(counts.items())}
        print(f"  {split:6s} {len(assignment[split]):4d} photos  "
              f"{len(files[split]):5d} images  boxes={by_name}")

    if possibly_augmented:
        print(f"\nNOTE: {possibly_augmented} valid/test photo(s) only exist as train-split "
              f"copies in the export, so the image kept for them may be an augmented one.")

    if args.dry_run:
        print("\nDry run - nothing written.")
        return

    if args.out_dir.exists():
        shutil.rmtree(args.out_dir)
    for split in ("train", "valid", "test"):
        (args.out_dir / split / "images").mkdir(parents=True)
        (args.out_dir / split / "labels").mkdir(parents=True)
        for img, lbl, _ in files[split]:
            shutil.copy2(img, args.out_dir / split / "images" / img.name)
            if lbl:
                shutil.copy2(lbl, args.out_dir / split / "labels" / lbl.name)

    # No 'path:' key on purpose. Ultralytics resolves a *relative* path against
    # its global settings['datasets_dir'], NOT against this file -- so 'path: .'
    # silently points at the wrong folder. With the key absent it falls back to
    # this yaml's own directory, which is what makes the dataset portable.
    test_frac = 1 - args.train_frac - args.valid_frac
    yaml_lines = [
        "# Foreign-object dataset, re-split by prepare_dataset.py.",
        f"# Stratified {args.train_frac:.0%}/{args.valid_frac:.0%}/{test_frac:.0%} "
        f"by source photo with seed {args.seed}.",
        "# Split paths are relative to THIS FILE (no 'path:' key -- see above).",
        "",
        "train: train/images",
        "val: valid/images",
        "test: test/images",
        "",
        f"nc: {len(names)}",
        "names:",
    ] + [f"  - {n}" for n in names]
    (args.out_dir / "data.yaml").write_text("\n".join(yaml_lines) + "\n")

    print(f"\nWrote {args.out_dir / 'data.yaml'}")
    print("\nNext:\n  python backend/foreign_object_detect/train.py")


if __name__ == "__main__":
    main()
