"""Step 1: list every package photo and whether it shows the package intact.

Reads data/siamese/orders/<order>/ and writes backend/siamese/data/image_metadata.csv.

Two folder layouts are understood, per order:

  O001/intact/*.jpg + O001/damaged/*.jpg   explicit, preferred for new orders
  O001/*.jpg                               the original layout: sorted by name,
                                           the first --intact-count are intact,
                                           the rest damaged

Paths are stored relative to the repo root with forward slashes, so the CSV
works on Windows, macOS and Linux alike.

    python backend/siamese/step1_metadata.py
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from package_verifier import METADATA_PATH, ORDERS_DIR, ROOT_DIR

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def images_in(folder: Path) -> list[Path]:
    return sorted(
        (p for p in folder.iterdir()
         if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS),
        key=lambda p: p.name.lower(),
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--orders-dir", type=Path, default=ORDERS_DIR)
    ap.add_argument("--intact-count", type=int, default=5,
                    help="flat layout only: how many of the sorted photos are intact")
    args = ap.parse_args()

    if not args.orders_dir.is_dir():
        raise SystemExit(f"Orders folder not found: {args.orders_dir}")

    rows = []
    for order in sorted(p for p in args.orders_dir.iterdir() if p.is_dir()):
        if (order / "intact").is_dir() and (order / "damaged").is_dir():
            labelled = ([(p, "intact") for p in images_in(order / "intact")]
                        + [(p, "damaged") for p in images_in(order / "damaged")])
            layout = "subfolders"
        else:
            images = images_in(order)
            labelled = [(p, "intact" if i < args.intact_count else "damaged")
                        for i, p in enumerate(images)]
            layout = "file order"
            if len(images) != 2 * args.intact_count:
                print(f"WARNING: {order.name} has {len(images)} images, expected "
                      f"{2 * args.intact_count}. Check which ones are intact.")

        n_intact = sum(state == "intact" for _, state in labelled)
        print(f"{order.name}: {n_intact} intact, {len(labelled) - n_intact} damaged "
              f"({layout})")
        if n_intact < 2 or n_intact == len(labelled):
            print(f"WARNING: {order.name} needs at least 2 intact and 1 damaged "
                  f"photo to contribute pairs.")

        for path, state in labelled:
            rows.append({
                "image_id": f"{order.name}/{path.stem}",
                "order_id": order.name,
                "state": state,
                "image_path": path.resolve().relative_to(ROOT_DIR).as_posix(),
            })

    if not rows:
        raise SystemExit(f"No images found under {args.orders_dir}")

    df = pd.DataFrame(rows)
    METADATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(METADATA_PATH, index=False)

    print(f"\nImages: {len(df)}   Orders: {df['order_id'].nunique()}")
    print(df["state"].value_counts().to_string())
    print(f"\nSaved to {METADATA_PATH}")
    print("Next: python backend/siamese/step2_pairs.py")


if __name__ == "__main__":
    main()
