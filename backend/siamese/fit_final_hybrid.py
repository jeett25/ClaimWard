from pathlib import Path
import json

import numpy as np
import pandas as pd


GLOBAL_PATH = Path("data/pair_similarities.csv")
PATCH_PATH = Path("data/pair_patch_similarities.csv")

OUTPUT_CONFIG = Path("data/hybrid_config.json")

ALPHAS = np.linspace(0.0, 1.0, 21)
N_THRESHOLDS = 1000
MIN_CHANGED_RECALL = 0.80


def compute_metrics(y_true, y_pred):
    changed_mask = y_true == 0
    same_mask = y_true == 1

    tn = np.sum((y_true == 0) & (y_pred == 0))
    fp = np.sum((y_true == 0) & (y_pred == 1))
    fn = np.sum((y_true == 1) & (y_pred == 0))
    tp = np.sum((y_true == 1) & (y_pred == 1))

    changed_recall = (
        tn / (tn + fp)
        if (tn + fp) > 0
        else 0.0
    )

    same_recall = (
        tp / (tp + fn)
        if (tp + fn) > 0
        else 0.0
    )

    balanced_accuracy = (
        changed_recall + same_recall
    ) / 2.0

    precision = (
        tp / (tp + fp)
        if (tp + fp) > 0
        else 0.0
    )

    f1 = (
        2 * precision * same_recall
        / (precision + same_recall)
        if (precision + same_recall) > 0
        else 0.0
    )

    return {
        "changed_recall": changed_recall,
        "same_recall": same_recall,
        "balanced_accuracy": balanced_accuracy,
        "precision": precision,
        "f1": f1,
        "tn": int(tn),
        "fp": int(fp),
        "fn": int(fn),
        "tp": int(tp),
    }


print("Loading scores...")

global_df = pd.read_csv(GLOBAL_PATH)
patch_df = pd.read_csv(PATCH_PATH)

df = global_df.merge(
    patch_df[["pair_id", "patch_similarity"]],
    on="pair_id",
    how="inner",
    validate="one_to_one",
)

print(f"Pairs loaded: {len(df)}")

global_scores = df["cosine_similarity"].to_numpy(dtype=float)
patch_scores = df["patch_similarity"].to_numpy(dtype=float)
labels = df["label"].to_numpy(dtype=int)


# ------------------------------------------------------------
# Fit normalization on full development dataset
# ------------------------------------------------------------

global_mean = float(global_scores.mean())
global_std = float(global_scores.std())

patch_mean = float(patch_scores.mean())
patch_std = float(patch_scores.std())

if global_std == 0:
    global_std = 1.0

if patch_std == 0:
    patch_std = 1.0


global_z = (
    global_scores - global_mean
) / global_std

patch_z = (
    patch_scores - patch_mean
) / patch_std


best = None


print("Searching alpha + threshold...")


for alpha in ALPHAS:

    hybrid_scores = (
        alpha * global_z
        +
        (1.0 - alpha) * patch_z
    )

    thresholds = np.linspace(
        hybrid_scores.min(),
        hybrid_scores.max(),
        N_THRESHOLDS,
    )

    for threshold in thresholds:

        predictions = (
            hybrid_scores >= threshold
        ).astype(int)

        metrics = compute_metrics(
            labels,
            predictions,
        )

        if (
            metrics["changed_recall"]
            < MIN_CHANGED_RECALL
        ):
            continue

        candidate = {
            "alpha_global": float(alpha),
            "alpha_patch": float(1.0 - alpha),
            "threshold": float(threshold),
            **metrics,
        }

        if best is None:
            best = candidate

        elif (
            candidate["balanced_accuracy"]
            >
            best["balanced_accuracy"]
        ):
            best = candidate

        elif np.isclose(
            candidate["balanced_accuracy"],
            best["balanced_accuracy"],
        ):
            if candidate["f1"] > best["f1"]:
                best = candidate


if best is None:
    raise RuntimeError(
        "No configuration satisfied the "
        "minimum changed recall requirement."
    )


config = {
    "model": "dinov2_vits14",

    "global_mean": global_mean,
    "global_std": global_std,

    "patch_mean": patch_mean,
    "patch_std": patch_std,

    "alpha_global": best["alpha_global"],
    "alpha_patch": best["alpha_patch"],

    "threshold": best["threshold"],

    "min_training_changed_recall": MIN_CHANGED_RECALL,

    "training_metrics": {
        "changed_recall": best["changed_recall"],
        "same_recall": best["same_recall"],
        "balanced_accuracy": best["balanced_accuracy"],
        "precision": best["precision"],
        "f1": best["f1"],

        "tn": best["tn"],
        "fp": best["fp"],
        "fn": best["fn"],
        "tp": best["tp"],
    },
}


OUTPUT_CONFIG.parent.mkdir(
    parents=True,
    exist_ok=True,
)


with open(
    OUTPUT_CONFIG,
    "w",
    encoding="utf-8",
) as f:

    json.dump(
        config,
        f,
        indent=4,
    )


print("\n======================================")
print("FINAL DEPLOYMENT CONFIG")
print("======================================")

print(
    f"Global mean:       "
    f"{global_mean:.6f}"
)

print(
    f"Global std:        "
    f"{global_std:.6f}"
)

print(
    f"Patch mean:        "
    f"{patch_mean:.6f}"
)

print(
    f"Patch std:         "
    f"{patch_std:.6f}"
)

print(
    f"Global weight:     "
    f"{best['alpha_global']:.2f}"
)

print(
    f"Patch weight:      "
    f"{best['alpha_patch']:.2f}"
)

print(
    f"Decision threshold:"
    f" {best['threshold']:.4f}"
)

print(
    f"Changed recall:    "
    f"{best['changed_recall']:.4f}"
)

print(
    f"Same recall:       "
    f"{best['same_recall']:.4f}"
)

print(
    f"Balanced accuracy: "
    f"{best['balanced_accuracy']:.4f}"
)

print(
    f"F1:                "
    f"{best['f1']:.4f}"
)

print(
    "\nSaved deployment config to:"
)

print(
    OUTPUT_CONFIG
)