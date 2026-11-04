"""Step 3: run every photo through DINOv2 once and cache the features.

Uses package_verifier's model and preprocessing, so the cache holds exactly
what the app will compute. Patch features are stored as float16 to keep the
file around 100-150 MB; it is gitignored and rebuilt by this script.

The first run downloads the DINOv2 weights (~350 MB) from GitHub.

    python backend/siamese/step3_features.py
"""
from __future__ import annotations

import pandas as pd
import torch
from tqdm import tqdm

from package_verifier import (
    DEVICE,
    FEATURES_PATH,
    IMAGE_SIZE,
    METADATA_PATH,
    MODEL_NAME,
    ROOT_DIR,
    extract_features,
    load_model,
)


def main() -> None:
    if not METADATA_PATH.is_file():
        raise SystemExit(f"{METADATA_PATH} not found. Run step1_metadata.py first.")
    df = pd.read_csv(METADATA_PATH)
    print(f"Images: {len(df)}   Orders: {df['order_id'].nunique()}")

    missing = [p for p in df["image_path"] if not (ROOT_DIR / p).is_file()]
    if missing:
        raise SystemExit(
            f"{len(missing)} image(s) listed in {METADATA_PATH.name} do not exist, "
            f"e.g. {missing[:3]}.\nRe-run step1_metadata.py."
        )

    model = load_model()

    features = {}
    for row in tqdm(df.itertuples(), total=len(df), desc="Extracting"):
        cls_embedding, patches = extract_features(model, ROOT_DIR / row.image_path)
        features[row.image_id] = {
            "cls": cls_embedding.half(),
            "patches": patches.half(),
        }

    torch.save({"model": MODEL_NAME, "image_size": IMAGE_SIZE, "features": features},
               FEATURES_PATH)

    first = next(iter(features.values()))
    size = FEATURES_PATH.stat().st_size / 1024 ** 2
    print(f"\nModel {MODEL_NAME} at {IMAGE_SIZE}px on {DEVICE}")
    print(f"CLS {tuple(first['cls'].shape)}, patches {tuple(first['patches'].shape)} "
          f"(first image)")
    print(f"Saved {len(features)} images to {FEATURES_PATH}  ({size:.0f} MB)")
    print("Next: python backend/siamese/step4_scores.py")


if __name__ == "__main__":
    main()
