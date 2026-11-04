"""Step 4: compute the three similarities for every pair.

Writes backend/siamese/data/pair_scores.csv and prints how well each similarity
separates "same" from "changed" on its own (ROC AUC: 0.5 is chance, 1.0 is
perfect), overall and per order.

    python backend/siamese/step4_scores.py
"""
from __future__ import annotations

import pandas as pd
import torch
from sklearn.metrics import roc_auc_score
from tqdm import tqdm

from package_verifier import (
    FEATURE_NAMES,
    FEATURES_PATH,
    IMAGE_SIZE,
    MODEL_NAME,
    PAIRS_PATH,
    SCORES_PATH,
    pair_features,
)


def main() -> None:
    for path, step in ((PAIRS_PATH, "step2_pairs.py"), (FEATURES_PATH, "step3_features.py")):
        if not path.is_file():
            raise SystemExit(f"{path} not found. Run {step} first.")

    cache = torch.load(FEATURES_PATH, map_location="cpu", weights_only=False)
    if (cache.get("model"), cache.get("image_size")) != (MODEL_NAME, IMAGE_SIZE):
        raise SystemExit(
            f"{FEATURES_PATH.name} was built with {cache.get('model')} at "
            f"{cache.get('image_size')}px, but package_verifier.py now uses "
            f"{MODEL_NAME} at {IMAGE_SIZE}px. Re-run step3_features.py."
        )
    features = cache["features"]
    pairs = pd.read_csv(PAIRS_PATH)

    missing = set(pairs["image1_id"]).union(pairs["image2_id"]) - set(features)
    if missing:
        raise SystemExit(f"No features for {len(missing)} image(s), e.g. "
                         f"{sorted(missing)[:3]}. Re-run step3_features.py.")

    rows = []
    with torch.no_grad():
        for pair in tqdm(pairs.itertuples(), total=len(pairs), desc="Scoring pairs"):
            a, b = features[pair.image1_id], features[pair.image2_id]
            rows.append(pair_features(a["cls"], a["patches"], b["cls"], b["patches"]))

    scores = pd.concat([pairs, pd.DataFrame(rows)], axis=1)
    scores.to_csv(SCORES_PATH, index=False)

    print("\nMean similarity by pair type:")
    print(scores.groupby("pair_type")[FEATURE_NAMES].mean().round(3).to_string())

    print("\nROC AUC of each similarity on its own (higher = better separation):")
    for name in FEATURE_NAMES:
        print(f"  {name:18s} {roc_auc_score(scores['label'], scores[name]):.3f}")

    print("\nPer order:")
    per_order = pd.DataFrame({
        order_id: {n: roc_auc_score(g["label"], g[n]) for n in FEATURE_NAMES}
        for order_id, g in scores.groupby("order_id")
    }).T
    print(per_order.round(3).to_string())

    print(f"\nSaved to {SCORES_PATH}")
    print("Next: python backend/siamese/step5_fit.py")


if __name__ == "__main__":
    main()
