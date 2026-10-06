from pathlib import Path
import pandas as pd
import torch
import torch.nn.functional as F

# ============================================================
# CONFIG
# ============================================================

PAIRS_PATH = Path("data/pairs.csv")
EMBEDDINGS_PATH = Path("data/dinov2_embeddings.pt")
OUTPUT_PATH = Path("data/pair_similarities.csv")

# ============================================================
# LOAD DATA
# ============================================================

print("Loading pairs...")
pairs_df = pd.read_csv(PAIRS_PATH)

print("Loading embeddings...")
embeddings = torch.load(
    EMBEDDINGS_PATH,
    map_location="cpu",
    weights_only=False
)

print(f"Pairs loaded: {len(pairs_df)}")
print(f"Embeddings loaded: {len(embeddings)}")

# ============================================================
# COMPUTE COSINE SIMILARITY
# ============================================================

similarities = []

for _, row in pairs_df.iterrows():

    image1_id = row["image1_id"]
    image2_id = row["image2_id"]

    # Safety check
    if image1_id not in embeddings:
        raise ValueError(
            f"Embedding not found for {image1_id}"
        )

    if image2_id not in embeddings:
        raise ValueError(
            f"Embedding not found for {image2_id}"
        )

    emb1 = embeddings[image1_id]["embedding"]
    emb2 = embeddings[image2_id]["embedding"]

    # Ensure shape = [1, 384]
    emb1 = emb1.unsqueeze(0)
    emb2 = emb2.unsqueeze(0)

    similarity = F.cosine_similarity(
        emb1,
        emb2,
        dim=1
    ).item()

    similarities.append(similarity)

# ============================================================
# ADD TO DATAFRAME
# ============================================================

pairs_df["cosine_similarity"] = similarities

# ============================================================
# SAVE
# ============================================================

pairs_df.to_csv(
    OUTPUT_PATH,
    index=False
)

# ============================================================
# SUMMARY
# ============================================================

print("\n======================================")
print("SIMILARITY CALCULATION COMPLETE")
print("======================================")

print(f"\nTotal pairs: {len(pairs_df)}")

print("\nOverall similarity:")
print(
    pairs_df["cosine_similarity"]
    .describe()
)

# ============================================================
# BY LABEL
# ============================================================

print("\n======================================")
print("SIMILARITY BY LABEL")
print("======================================")

label_stats = (
    pairs_df
    .groupby("label")["cosine_similarity"]
    .agg([
        "count",
        "mean",
        "std",
        "min",
        "max"
    ])
)

print(label_stats)

# ============================================================
# BY PAIR TYPE
# ============================================================

print("\n======================================")
print("SIMILARITY BY PAIR TYPE")
print("======================================")

pair_type_stats = (
    pairs_df
    .groupby("pair_type")["cosine_similarity"]
    .agg([
        "count",
        "mean",
        "std",
        "min",
        "max"
    ])
)

print(pair_type_stats)

# ============================================================
# PER ORDER
# ============================================================

print("\n======================================")
print("MEAN SIMILARITY PER ORDER / TYPE")
print("======================================")

order_stats = (
    pairs_df
    .groupby(
        ["order_id", "pair_type"]
    )["cosine_similarity"]
    .mean()
    .unstack()
)

print(order_stats)

print("\nSaved to:")
print(OUTPUT_PATH)