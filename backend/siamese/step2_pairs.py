"""Step 2: build the reference-vs-customer pairs the verifier is fitted on.

Pairs mirror how the app is used -- the reference is always an intact package:

  intact  <-> intact    label 1  same condition
  intact  <-> damaged   label 0  condition changed

The previous pipeline also counted damaged <-> damaged pairs as "same". That is
not a question the app ever asks, and those pairs made up half of the "same"
class, so the weights were tuned for the wrong problem: on reference-style pairs
the local (patch) signal separates better, yet the fit leaned on the global one.

Pairs never cross orders: comparing two different packages is not the task.

    python backend/siamese/step2_pairs.py
"""
from __future__ import annotations

from itertools import combinations

import pandas as pd

from package_verifier import METADATA_PATH, PAIRS_PATH


def main() -> None:
    if not METADATA_PATH.is_file():
        raise SystemExit(f"{METADATA_PATH} not found. Run step1_metadata.py first.")
    df = pd.read_csv(METADATA_PATH)

    pairs = []
    for order_id, group in df.groupby("order_id"):
        intact = group[group["state"] == "intact"].to_dict("records")
        damaged = group[group["state"] == "damaged"].to_dict("records")

        for ref, cust in combinations(intact, 2):
            pairs.append((order_id, ref, cust, "intact_intact", 1))
        for ref in intact:
            for cust in damaged:
                pairs.append((order_id, ref, cust, "intact_damaged", 0))

    pairs_df = pd.DataFrame([{
        "pair_id": f"P{i:04d}",
        "order_id": order_id,
        "image1_id": ref["image_id"],
        "image2_id": cust["image_id"],
        "pair_type": pair_type,
        "label": label,
    } for i, (order_id, ref, cust, pair_type, label) in enumerate(pairs, start=1)])

    pairs_df.to_csv(PAIRS_PATH, index=False)

    print(f"Total pairs: {len(pairs_df)}  from {pairs_df['order_id'].nunique()} orders")
    print(pairs_df["pair_type"].value_counts().to_string())
    print(f"\nSaved to {PAIRS_PATH}")
    print("Next: python backend/siamese/step3_features.py")


if __name__ == "__main__":
    main()
