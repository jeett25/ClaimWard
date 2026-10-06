from pathlib import Path
from itertools import combinations
import pandas as pd

# ============================================================
# CONFIG
# ============================================================

METADATA_PATH = Path("data/image_metadata.csv")
OUTPUT_PATH = Path("data/pairs.csv")

# ============================================================
# LOAD METADATA
# ============================================================

df = pd.read_csv(METADATA_PATH)

print("Metadata loaded successfully.")
print(f"Images: {len(df)}")
print(f"Orders: {df['order_id'].nunique()}")

pairs = []

# ============================================================
# PROCESS EACH ORDER SEPARATELY
# ============================================================

for order_id, group in df.groupby("order_id"):

    intact = group[group["state"] == "intact"]
    damaged = group[group["state"] == "damaged"]

    print(
        f"{order_id}: "
        f"{len(intact)} intact, "
        f"{len(damaged)} damaged"
    )

    # --------------------------------------------------------
    # 1. INTACT <-> INTACT
    # Same condition = label 1
    # --------------------------------------------------------

    for (_, img1), (_, img2) in combinations(
        intact.iterrows(), 2
    ):
        pairs.append({
            "order_id": order_id,

            "image1_id": img1["image_id"],
            "image1_path": img1["image_path"],
            "image1_state": img1["state"],

            "image2_id": img2["image_id"],
            "image2_path": img2["image_path"],
            "image2_state": img2["state"],

            "pair_type": "intact_intact",
            "label": 1
        })

    # --------------------------------------------------------
    # 2. DAMAGED <-> DAMAGED
    # Same damage condition = label 1
    # --------------------------------------------------------

    for (_, img1), (_, img2) in combinations(
        damaged.iterrows(), 2
    ):
        pairs.append({
            "order_id": order_id,

            "image1_id": img1["image_id"],
            "image1_path": img1["image_path"],
            "image1_state": img1["state"],

            "image2_id": img2["image_id"],
            "image2_path": img2["image_path"],
            "image2_state": img2["state"],

            "pair_type": "damaged_damaged",
            "label": 1
        })

    # --------------------------------------------------------
    # 3. INTACT <-> DAMAGED
    # Condition changed = label 0
    # --------------------------------------------------------

    for _, img1 in intact.iterrows():

        for _, img2 in damaged.iterrows():

            pairs.append({
                "order_id": order_id,

                "image1_id": img1["image_id"],
                "image1_path": img1["image_path"],
                "image1_state": img1["state"],

                "image2_id": img2["image_id"],
                "image2_path": img2["image_path"],
                "image2_state": img2["state"],

                "pair_type": "intact_damaged",
                "label": 0
            })

# ============================================================
# CREATE DATAFRAME
# ============================================================

pairs_df = pd.DataFrame(pairs)

# Add unique pair ID
pairs_df.insert(
    0,
    "pair_id",
    [f"P{i:04d}" for i in range(1, len(pairs_df) + 1)]
)

# ============================================================
# SAVE
# ============================================================

pairs_df.to_csv(
    OUTPUT_PATH,
    index=False
)

# ============================================================
# VALIDATION
# ============================================================

print("\n======================================")
print("PAIR GENERATION COMPLETE")
print("======================================")

print(f"\nTotal pairs: {len(pairs_df)}")

print("\nPairs by type:")
print(pairs_df["pair_type"].value_counts())

print("\nPairs by label:")
print(pairs_df["label"].value_counts())

print("\nPairs per order:")
print(pairs_df["order_id"].value_counts().sort_index())

print("\nSaved to:")
print(OUTPUT_PATH)

print("\nFirst 10 pairs:")
print(pairs_df.head(10).to_string(index=False))