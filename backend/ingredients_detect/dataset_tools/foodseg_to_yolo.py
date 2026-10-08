"""Convert the FoodSeg103 semantic-segmentation dataset into YOLO detection labels.

FoodSeg103 ships pixel masks (one class id per pixel), while our ingredient model
is a YOLO box detector. For every class we are importing, each *disconnected*
region of that class becomes one box; regions smaller than --min-area-frac are
dropped as annotation noise.

Only classes listed in class_mapping.json are imported. Classes we already own
(apple, tomato, rice, ...) are skipped so our existing Roboflow boxes stay the
single source of truth for them.

FoodSeg103 has no test split, so a deterministic half of its validation images is
routed to test -- otherwise the test set would only ever cover our original 53
classes and the new ones would never be measured.

    python backend/ingredients_detect/dataset_tools/foodseg_to_yolo.py
    python backend/ingredients_detect/dataset_tools/foodseg_to_yolo.py --limit 40
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import CLASS_MAPPING_PATH, FOODSEG_RAW_DIR, MERGED_DATASET_DIR  # noqa: E402

# FoodSeg103 parquet -> which YOLO split(s) it feeds
SOURCE_FILES = {
    "train": "train-*.parquet",
    "valid": "validation-*.parquet",
}


def load_mapping(path: Path) -> tuple[dict[int, int], list[str]]:
    """Return {foodseg_class_id: merged_class_id} and the merged class-name list."""
    cfg = json.loads(path.read_text())
    mapping = {int(k): int(v) for k, v in cfg["foodseg_id_to_merged_id"].items()}
    return mapping, cfg["merged_names"]


def decode_image(cell) -> Image.Image:
    """HF image columns arrive as {'bytes': ..., 'path': ...} or raw bytes."""
    if isinstance(cell, dict):
        cell = cell.get("bytes") or cell.get("path")
    if isinstance(cell, (bytes, bytearray)):
        return Image.open(io.BytesIO(cell))
    return Image.open(cell)


def destination(source_split: str, stem: str, test_frac: float) -> str:
    """Route validation rows to valid/test deterministically.

    Hashing the filename (rather than using row order) keeps the assignment
    stable across runs and independent of how the parquet files are ordered.
    """
    if source_split != "valid" or test_frac <= 0:
        return source_split
    digest = hashlib.md5(stem.encode()).hexdigest()
    return "test" if (int(digest[:8], 16) % 1000) < test_frac * 1000 else "valid"


def mask_to_boxes(
    mask: np.ndarray,
    foodseg_id: int,
    min_area_frac: float,
    min_side_px: int,
) -> list[tuple[int, int, int, int]]:
    """Split one class's pixels into disconnected blobs and return their boxes.

    Semantic masks carry no instance information, so touching items of the same
    class unavoidably come out as a single box. Separating blobs recovers the
    instances that *are* visually separate, which is the best available
    approximation for per-item counting.
    """
    binary = (mask == foodseg_id).astype(np.uint8)
    if not binary.any():
        return []

    # Close 1px gaps so anti-aliased mask edges don't shatter one item into many.
    kernel = np.ones((3, 3), np.uint8)
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)

    count, _, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    min_area = max(int(min_area_frac * mask.size), 1)

    boxes = []
    for i in range(1, count):  # 0 is background
        x, y, w, h, area = stats[i]
        if area < min_area or w < min_side_px or h < min_side_px:
            continue
        boxes.append((x, y, w, h))
    return boxes


def convert_source(
    parquet_paths: list[Path],
    source_split: str,
    mapping: dict[int, int],
    out_dir: Path,
    max_size: int,
    min_area_frac: float,
    min_side_px: int,
    test_frac: float,
    limit: int | None,
    stats: dict,
) -> None:
    written = 0

    for pq in sorted(parquet_paths):
        df = pd.read_parquet(pq)
        for row_idx, row in df.iterrows():
            if limit is not None and written >= limit:
                return

            mask_img = decode_image(row["label"])
            mask = np.array(mask_img)
            if mask.ndim == 3:  # some masks are stored RGB; class id is in channel 0
                mask = mask[:, :, 0]

            present = [c for c in np.unique(mask).tolist() if c in mapping]
            if not present:
                stats["skipped"] += 1
                continue

            image = decode_image(row["image"]).convert("RGB")
            if image.size != (mask.shape[1], mask.shape[0]):
                mask_img = mask_img.resize(image.size, Image.NEAREST)
                mask = np.array(mask_img)
                if mask.ndim == 3:
                    mask = mask[:, :, 0]

            h, w = mask.shape[:2]
            lines = []
            for foodseg_id in present:
                for bx, by, bw, bh in mask_to_boxes(
                    mask, foodseg_id, min_area_frac, min_side_px
                ):
                    merged_id = mapping[foodseg_id]
                    cx, cy = (bx + bw / 2) / w, (by + bh / 2) / h
                    nw, nh = bw / w, bh / h
                    if nw <= 0 or nh <= 0:
                        continue
                    lines.append(f"{merged_id} {cx:.6f} {cy:.6f} {nw:.6f} {nh:.6f}")
                    stats["per_class"][merged_id] = stats["per_class"].get(merged_id, 0) + 1

            if not lines:
                stats["skipped"] += 1
                continue

            # Cap resolution: FoodSeg103 originals run very large, which wastes
            # disk and training time. Boxes are normalised, so this is lossless
            # for the labels.
            if max_size and max(image.size) > max_size:
                scale = max_size / max(image.size)
                image = image.resize(
                    (round(image.width * scale), round(image.height * scale)),
                    Image.LANCZOS,
                )

            stem = f"foodseg_{source_split}_{pq.stem.split('-')[1]}_{row_idx:05d}"
            dest = destination(source_split, stem, test_frac)
            img_dir, lbl_dir = out_dir / dest / "images", out_dir / dest / "labels"
            img_dir.mkdir(parents=True, exist_ok=True)
            lbl_dir.mkdir(parents=True, exist_ok=True)

            image.save(img_dir / f"{stem}.jpg", quality=92)
            (lbl_dir / f"{stem}.txt").write_text("\n".join(lines) + "\n")

            stats["written"][dest] = stats["written"].get(dest, 0) + 1
            stats["boxes"] += len(lines)
            written += 1
            if written % 250 == 0:
                print(f"  [{source_split}] {written} images converted")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw-dir", type=Path, default=FOODSEG_RAW_DIR,
                    help="folder holding the downloaded FoodSeg103 .parquet files")
    ap.add_argument("--out-dir", type=Path, default=MERGED_DATASET_DIR,
                    help="merged dataset root to write images/ and labels/ into")
    ap.add_argument("--mapping", type=Path, default=CLASS_MAPPING_PATH)
    ap.add_argument("--max-size", type=int, default=1280,
                    help="downscale so the longest side is at most this (0 = keep original)")
    ap.add_argument("--min-area-frac", type=float, default=0.001,
                    help="drop blobs smaller than this fraction of the image (0.001 = 0.1%%)")
    ap.add_argument("--min-side-px", type=int, default=8,
                    help="drop boxes thinner than this many pixels")
    ap.add_argument("--test-frac", type=float, default=0.5,
                    help="fraction of FoodSeg validation images routed to test (0 = none)")
    ap.add_argument("--limit", type=int, default=None,
                    help="only convert N images per source split (quick trial run)")
    args = ap.parse_args()

    mapping, names = load_mapping(args.mapping)
    print(f"Importing {len(mapping)} FoodSeg103 classes -> merged ids "
          f"{min(mapping.values())}..{max(mapping.values())}")

    if not args.raw_dir.is_dir():
        raise SystemExit(
            f"Raw data not found: {args.raw_dir}\n"
            f"Download the parquet files first (see dataset_tools/README.md)."
        )

    stats = {"written": {}, "boxes": 0, "skipped": 0, "per_class": {}}
    for source_split, pattern in SOURCE_FILES.items():
        files = list(args.raw_dir.glob(pattern))
        if not files:
            print(f"WARNING: no parquet matching {pattern} in {args.raw_dir}; "
                  f"skipping {source_split}")
            continue
        print(f"\n[{source_split}] reading {len(files)} parquet file(s)")
        convert_source(files, source_split, mapping, args.out_dir, args.max_size,
                       args.min_area_frac, args.min_side_px, args.test_frac,
                       args.limit, stats)

    print("\n" + "=" * 52)
    print("FOODSEG103 -> YOLO CONVERSION COMPLETE")
    print("=" * 52)
    for split in ("train", "valid", "test"):
        if split in stats["written"]:
            print(f"  {split:6s} {stats['written'][split]:6d} images")
    print(f"  boxes written: {stats['boxes']}")
    print(f"  images skipped (no imported class): {stats['skipped']}")

    if stats["per_class"]:
        print("\nBoxes per imported class:")
        for cid in sorted(stats["per_class"]):
            print(f"  {cid:3d} {names[cid]:26s} {stats['per_class'][cid]:6d}")
        missing = [c for c in sorted(set(mapping.values())) if c not in stats["per_class"]]
        if missing:
            print(f"\nNo boxes found for {len(missing)} class(es): "
                  f"{', '.join(names[c] for c in missing)}")

    print(f"\nOutput: {args.out_dir}")
    print("\nNext:\n"
          "  python backend/ingredients_detect/dataset_tools/build_merged_dataset.py")


if __name__ == "__main__":
    main()
