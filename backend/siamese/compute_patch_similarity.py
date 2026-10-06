from pathlib import Path

import pandas as pd
import torch
import torch.nn.functional as F
from tqdm import tqdm


# ============================================================
# CONFIG
# ============================================================

PAIRS_PATH = Path("data/pairs.csv")

PATCH_EMBEDDINGS_PATH = Path(
    "data/dinov2_patch_embeddings.pt"
)

OUTPUT_PATH = Path(
    "data/pair_patch_similarities.csv"
)


# ============================================================
# DEVICE
# ============================================================

DEVICE = torch.device(
    "cuda" if torch.cuda.is_available() else "cpu"
)

print("Using device:", DEVICE)

if DEVICE.type == "cuda":
    print(
        "GPU:",
        torch.cuda.get_device_name(0)
    )


# ============================================================
# LOAD DATA
# ============================================================

print("\nLoading pairs...")

pairs_df = pd.read_csv(
    PAIRS_PATH
)

print(
    f"Pairs loaded: {len(pairs_df)}"
)


print("\nLoading patch embeddings...")

patch_data = torch.load(
    PATCH_EMBEDDINGS_PATH,
    map_location="cpu",
    weights_only=False
)

print(
    f"Images with patch embeddings: "
    f"{len(patch_data)}"
)


# ============================================================
# PATCH MATCHING FUNCTION
# ============================================================

def compute_patch_similarity(
    patches_a,
    patches_b
):

    """
    patches_a: [256, 384]
    patches_b: [256, 384]

    Returns:
        symmetric local patch similarity
    """

    # --------------------------------------------------------
    # MOVE TO GPU
    # --------------------------------------------------------

    patches_a = patches_a.to(DEVICE)
    patches_b = patches_b.to(DEVICE)

    # --------------------------------------------------------
    # NORMALIZE EACH PATCH VECTOR
    # --------------------------------------------------------

    patches_a = F.normalize(
        patches_a,
        p=2,
        dim=1
    )

    patches_b = F.normalize(
        patches_b,
        p=2,
        dim=1
    )

    # --------------------------------------------------------
    # ALL-TO-ALL COSINE SIMILARITY
    #
    # [256,384] x [384,256]
    # =
    # [256,256]
    # --------------------------------------------------------

    similarity_matrix = (
        patches_a @ patches_b.T
    )

    # --------------------------------------------------------
    # A -> B
    #
    # For every patch in A,
    # find best matching patch in B
    # --------------------------------------------------------

    best_a_to_b = (
        similarity_matrix
        .max(dim=1)
        .values
    )

    score_a_to_b = (
        best_a_to_b.mean()
    )

    # --------------------------------------------------------
    # B -> A
    # --------------------------------------------------------

    best_b_to_a = (
        similarity_matrix
        .max(dim=0)
        .values
    )

    score_b_to_a = (
        best_b_to_a.mean()
    )

    # --------------------------------------------------------
    # SYMMETRIC SCORE
    # --------------------------------------------------------

    symmetric_score = (
        score_a_to_b
        +
        score_b_to_a
    ) / 2

    return symmetric_score.item()


# ============================================================
# COMPUTE ALL PAIRS
# ============================================================

patch_scores = []

print(
    "\nComputing local patch similarities...\n"
)

with torch.no_grad():

    for _, row in tqdm(
        pairs_df.iterrows(),
        total=len(pairs_df),
        desc="Processing pairs"
    ):

        image1_id = row["image1_id"]
        image2_id = row["image2_id"]

        # ----------------------------------------------------
        # SAFETY CHECK
        # ----------------------------------------------------

        if image1_id not in patch_data:
            raise ValueError(
                f"Missing patch embeddings for "
                f"{image1_id}"
            )

        if image2_id not in patch_data:
            raise ValueError(
                f"Missing patch embeddings for "
                f"{image2_id}"
            )

        # ----------------------------------------------------
        # GET PATCH EMBEDDINGS
        # ----------------------------------------------------

        patches1 = (
            patch_data[image1_id]
            ["patch_embeddings"]
        )

        patches2 = (
            patch_data[image2_id]
            ["patch_embeddings"]
        )

        # ----------------------------------------------------
        # COMPUTE LOCAL SIMILARITY
        # ----------------------------------------------------

        score = compute_patch_similarity(
            patches1,
            patches2
        )

        patch_scores.append(
            score
        )


# ============================================================
# ADD SCORE
# ============================================================

pairs_df[
    "patch_similarity"
] = patch_scores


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
print("PATCH SIMILARITY COMPLETE")
print("======================================")

print(
    f"\nTotal pairs: {len(pairs_df)}"
)


# ============================================================
# OVERALL
# ============================================================

print(
    "\nOverall patch similarity:"
)

print(
    pairs_df[
        "patch_similarity"
    ].describe()
)


# ============================================================
# BY LABEL
# ============================================================

print("\n======================================")
print("PATCH SIMILARITY BY LABEL")
print("======================================")

label_stats = (
    pairs_df
    .groupby("label")[
        "patch_similarity"
    ]
    .agg([
        "count",
        "mean",
        "std",
        "min",
        "max"
    ])
)

print(
    label_stats
)


# ============================================================
# BY PAIR TYPE
# ============================================================

print("\n======================================")
print("PATCH SIMILARITY BY PAIR TYPE")
print("======================================")

pair_type_stats = (
    pairs_df
    .groupby("pair_type")[
        "patch_similarity"
    ]
    .agg([
        "count",
        "mean",
        "std",
        "min",
        "max"
    ])
)

print(
    pair_type_stats
)


# ============================================================
# PER ORDER
# ============================================================

print("\n======================================")
print("MEAN PATCH SIMILARITY PER ORDER / TYPE")
print("======================================")

order_stats = (
    pairs_df
    .groupby(
        [
            "order_id",
            "pair_type"
        ]
    )[
        "patch_similarity"
    ]
    .mean()
    .unstack()
)

print(
    order_stats
)


# ============================================================
# GPU MEMORY
# ============================================================

if DEVICE.type == "cuda":

    allocated = (
        torch.cuda.memory_allocated()
        / (1024 ** 2)
    )

    reserved = (
        torch.cuda.memory_reserved()
        / (1024 ** 2)
    )

    print("\nGPU memory:")

    print(
        f"Allocated: "
        f"{allocated:.2f} MB"
    )

    print(
        f"Reserved: "
        f"{reserved:.2f} MB"
    )


print("\nSaved to:")
print(
    OUTPUT_PATH
)