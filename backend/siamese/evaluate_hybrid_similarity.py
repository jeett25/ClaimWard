from pathlib import Path

import numpy as np
import pandas as pd

from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    roc_auc_score,
    confusion_matrix,
)


# ============================================================
# CONFIG
# ============================================================

GLOBAL_PATH = Path(
    "data/pair_similarities.csv"
)

PATCH_PATH = Path(
    "data/pair_patch_similarities.csv"
)

OUTPUT_RESULTS = Path(
    "data/hybrid_cross_validation_results.csv"
)

OUTPUT_PREDICTIONS = Path(
    "data/hybrid_cv_predictions.csv"
)

OUTPUT_MERGED = Path(
    "data/hybrid_scores_all_pairs.csv"
)

N_FOLDS = 5


# Fusion weights:
#
# alpha = 1.0
# means only global
#
# alpha = 0.0
# means only patch
#
# hybrid =
# alpha * global
# +
# (1-alpha) * patch

ALPHAS = np.linspace(
    0.0,
    1.0,
    21
)


# Number of candidate thresholds
N_THRESHOLDS = 1000


# ============================================================
# LOAD GLOBAL SCORES
# ============================================================

print("Loading global similarity scores...")

global_df = pd.read_csv(
    GLOBAL_PATH
)

print(
    f"Global pairs: {len(global_df)}"
)


# ============================================================
# LOAD PATCH SCORES
# ============================================================

print(
    "\nLoading patch similarity scores..."
)

patch_df = pd.read_csv(
    PATCH_PATH
)

print(
    f"Patch pairs: {len(patch_df)}"
)


# ============================================================
# VALIDATE COLUMNS
# ============================================================

required_global = {
    "pair_id",
    "order_id",
    "label",
    "cosine_similarity",
}

required_patch = {
    "pair_id",
    "patch_similarity",
}


missing_global = (
    required_global
    - set(global_df.columns)
)

missing_patch = (
    required_patch
    - set(patch_df.columns)
)


if missing_global:

    raise ValueError(
        f"Missing global columns: "
        f"{missing_global}"
    )


if missing_patch:

    raise ValueError(
        f"Missing patch columns: "
        f"{missing_patch}"
    )


# ============================================================
# MERGE
# ============================================================

print("\nMerging global + patch scores...")


# Keep all original pair information
# from the global CSV

patch_scores_only = (
    patch_df[
        [
            "pair_id",
            "patch_similarity"
        ]
    ]
)


df = global_df.merge(
    patch_scores_only,
    on="pair_id",
    how="inner",
    validate="one_to_one"
)


print(
    f"Merged pairs: {len(df)}"
)


# ============================================================
# SAFETY CHECKS
# ============================================================

if len(df) != len(global_df):

    raise ValueError(
        "Merged dataset size does not match "
        "global dataset size."
    )


if df[
    "patch_similarity"
].isna().any():

    raise ValueError(
        "Missing patch similarity values."
    )


# Save merged raw scores
df.to_csv(
    OUTPUT_MERGED,
    index=False
)


# ============================================================
# ORDER LIST
# ============================================================

orders = sorted(
    df["order_id"].unique()
)


print(
    f"\nOrders: {len(orders)}"
)

print(
    orders
)


# ============================================================
# CREATE 5 ORDER-WISE FOLDS
# ============================================================

folds = np.array_split(
    np.array(orders),
    N_FOLDS
)


# ============================================================
# STANDARDIZATION
# ============================================================

def standardize_train_test(
    train_values,
    test_values
):

    """
    Standardize using ONLY training-fold
    statistics.

    Prevents test leakage.
    """

    mean = (
        train_values.mean()
    )

    std = (
        train_values.std()
    )

    if std == 0:

        std = 1.0


    train_scaled = (
        train_values - mean
    ) / std


    test_scaled = (
        test_values - mean
    ) / std


    return (
        train_scaled,
        test_scaled,
        mean,
        std
    )


# ============================================================
# FIND BEST THRESHOLD
# ============================================================

def find_best_threshold(
    y_true,
    scores
):

    thresholds = np.linspace(
        scores.min(),
        scores.max(),
        N_THRESHOLDS
    )


    best_threshold = None
    best_balanced_accuracy = -1


    for threshold in thresholds:

        predictions = (
            scores >= threshold
        ).astype(int)


        score = (
            balanced_accuracy_score(
                y_true,
                predictions
            )
        )


        if score > best_balanced_accuracy:

            best_balanced_accuracy = (
                score
            )

            best_threshold = (
                threshold
            )


    return (
        best_threshold,
        best_balanced_accuracy
    )


# ============================================================
# FIND BEST HYBRID WEIGHT
# ============================================================

def find_best_alpha_and_threshold(
    y_train,
    global_train,
    patch_train
):

    """
    Search fusion weight and threshold
    using TRAIN ORDERS ONLY.
    """


    best_alpha = None

    best_threshold = None

    best_balanced_accuracy = -1


    for alpha in ALPHAS:

        hybrid_train = (

            alpha
            * global_train

            +

            (1.0 - alpha)
            * patch_train

        )


        threshold, bal_acc = (
            find_best_threshold(
                y_train,
                hybrid_train
            )
        )


        if bal_acc > best_balanced_accuracy:

            best_balanced_accuracy = (
                bal_acc
            )

            best_alpha = (
                alpha
            )

            best_threshold = (
                threshold
            )


    return (
        best_alpha,
        best_threshold,
        best_balanced_accuracy
    )


# ============================================================
# STORAGE
# ============================================================

results = []

all_predictions = []


# ============================================================
# CROSS VALIDATION
# ============================================================

print(
    "\n======================================"
)

print(
    "HYBRID ORDER-WISE CROSS VALIDATION"
)

print(
    "======================================"
)


for fold_number, test_orders in enumerate(
    folds,
    start=1
):


    test_orders = [
        str(x)
        for x in test_orders
    ]


    # ========================================================
    # SPLIT BY ORDER
    # ========================================================

    train_df = df[
        ~df[
            "order_id"
        ].isin(
            test_orders
        )
    ].copy()


    test_df = df[
        df[
            "order_id"
        ].isin(
            test_orders
        )
    ].copy()


    train_orders = sorted(
        train_df[
            "order_id"
        ].unique()
    )


    print(
        f"\nFold {fold_number}"
    )

    print(
        "--------------------------------------"
    )

    print(
        "Train orders:",
        train_orders
    )

    print(
        "Test orders:",
        test_orders
    )


    # ========================================================
    # TRAIN LABELS
    # ========================================================

    y_train = (
        train_df[
            "label"
        ].values
    )


    y_test = (
        test_df[
            "label"
        ].values
    )


    # ========================================================
    # RAW GLOBAL SCORES
    # ========================================================

    global_train_raw = (
        train_df[
            "cosine_similarity"
        ].values
    )

    global_test_raw = (
        test_df[
            "cosine_similarity"
        ].values
    )


    # ========================================================
    # RAW PATCH SCORES
    # ========================================================

    patch_train_raw = (
        train_df[
            "patch_similarity"
        ].values
    )

    patch_test_raw = (
        test_df[
            "patch_similarity"
        ].values
    )


    # ========================================================
    # STANDARDIZE GLOBAL
    #
    # Training statistics only
    # ========================================================

    (
        global_train,
        global_test,
        global_mean,
        global_std

    ) = standardize_train_test(

        global_train_raw,
        global_test_raw
    )


    # ========================================================
    # STANDARDIZE PATCH
    # ========================================================

    (
        patch_train,
        patch_test,
        patch_mean,
        patch_std

    ) = standardize_train_test(

        patch_train_raw,
        patch_test_raw
    )


    # ========================================================
    # SEARCH ALPHA + THRESHOLD
    #
    # TRAIN FOLD ONLY
    # ========================================================

    (
        best_alpha,
        threshold,
        train_bal_acc

    ) = find_best_alpha_and_threshold(

        y_train,

        global_train,

        patch_train
    )


    print(
        f"Selected alpha: "
        f"{best_alpha:.2f}"
    )

    print(
        f"Global weight: "
        f"{best_alpha:.2f}"
    )

    print(
        f"Patch weight:  "
        f"{1.0 - best_alpha:.2f}"
    )

    print(
        f"Selected threshold: "
        f"{threshold:.4f}"
    )

    print(
        f"Training balanced accuracy: "
        f"{train_bal_acc:.4f}"
    )


    # ========================================================
    # COMPUTE TEST HYBRID SCORE
    # ========================================================

    hybrid_test = (

        best_alpha
        * global_test

        +

        (1.0 - best_alpha)
        * patch_test

    )


    # ========================================================
    # PREDICT
    # ========================================================

    y_pred = (
        hybrid_test
        >= threshold
    ).astype(int)


    # ========================================================
    # METRICS
    # ========================================================

    accuracy = (
        accuracy_score(
            y_test,
            y_pred
        )
    )


    balanced_acc = (
        balanced_accuracy_score(
            y_test,
            y_pred
        )
    )


    precision = (
        precision_score(
            y_test,
            y_pred,
            zero_division=0
        )
    )


    same_recall = (
        recall_score(
            y_test,
            y_pred,
            pos_label=1,
            zero_division=0
        )
    )


    f1 = (
        f1_score(
            y_test,
            y_pred,
            zero_division=0
        )
    )


    auc = (
        roc_auc_score(
            y_test,
            hybrid_test
        )
    )


    # ========================================================
    # CONFUSION MATRIX
    # ========================================================

    cm = confusion_matrix(
        y_test,
        y_pred,
        labels=[0, 1]
    )


    tn, fp, fn, tp = (
        cm.ravel()
    )


    # ========================================================
    # CHANGE / TAMPERING RECALL
    # ========================================================

    changed_recall = (

        tn
        /
        (tn + fp)

        if (tn + fp) > 0

        else 0

    )


    # ========================================================
    # PRINT FOLD RESULTS
    # ========================================================

    print(
        f"Accuracy:           "
        f"{accuracy:.4f}"
    )

    print(
        f"Balanced accuracy:  "
        f"{balanced_acc:.4f}"
    )

    print(
        f"Precision:          "
        f"{precision:.4f}"
    )

    print(
        f"Same recall:        "
        f"{same_recall:.4f}"
    )

    print(
        f"Changed recall:     "
        f"{changed_recall:.4f}"
    )

    print(
        f"F1:                 "
        f"{f1:.4f}"
    )

    print(
        f"ROC-AUC:            "
        f"{auc:.4f}"
    )


    print(
        "\nConfusion Matrix"
    )

    print(
        f"TN: {tn}   FP: {fp}"
    )

    print(
        f"FN: {fn}   TP: {tp}"
    )


    # ========================================================
    # SAVE FOLD RESULT
    # ========================================================

    results.append({

        "fold":
            fold_number,

        "test_orders":
            ",".join(
                test_orders
            ),

        "alpha_global":
            best_alpha,

        "alpha_patch":
            1.0 - best_alpha,

        "threshold":
            threshold,

        "global_train_mean":
            global_mean,

        "global_train_std":
            global_std,

        "patch_train_mean":
            patch_mean,

        "patch_train_std":
            patch_std,

        "train_balanced_accuracy":
            train_bal_acc,

        "test_accuracy":
            accuracy,

        "test_balanced_accuracy":
            balanced_acc,

        "precision":
            precision,

        "same_recall":
            same_recall,

        "changed_recall":
            changed_recall,

        "f1":
            f1,

        "roc_auc":
            auc,

        "tn":
            tn,

        "fp":
            fp,

        "fn":
            fn,

        "tp":
            tp,
    })


    # ========================================================
    # SAVE TEST PREDICTIONS
    # ========================================================

    fold_predictions = (
        test_df.copy()
    )


    fold_predictions[
        "fold"
    ] = fold_number


    fold_predictions[
        "global_z"
    ] = global_test


    fold_predictions[
        "patch_z"
    ] = patch_test


    fold_predictions[
        "alpha_global"
    ] = best_alpha


    fold_predictions[
        "alpha_patch"
    ] = (
        1.0
        - best_alpha
    )


    fold_predictions[
        "hybrid_score"
    ] = hybrid_test


    fold_predictions[
        "threshold"
    ] = threshold


    fold_predictions[
        "predicted_label"
    ] = y_pred


    fold_predictions[
        "correct"
    ] = (

        fold_predictions[
            "label"
        ]

        ==

        fold_predictions[
            "predicted_label"
        ]

    ).astype(int)


    all_predictions.append(
        fold_predictions
    )


# ============================================================
# RESULT DATAFRAMES
# ============================================================

results_df = pd.DataFrame(
    results
)


predictions_df = pd.concat(
    all_predictions,
    ignore_index=True
)


# ============================================================
# SAVE RESULTS
# ============================================================

results_df.to_csv(
    OUTPUT_RESULTS,
    index=False
)


predictions_df.to_csv(
    OUTPUT_PREDICTIONS,
    index=False
)


# ============================================================
# SUMMARY
# ============================================================

print(
    "\n======================================"
)

print(
    "HYBRID CROSS VALIDATION SUMMARY"
)

print(
    "======================================"
)


summary_metrics = [

    "alpha_global",

    "alpha_patch",

    "threshold",

    "test_accuracy",

    "test_balanced_accuracy",

    "precision",

    "same_recall",

    "changed_recall",

    "f1",

    "roc_auc",
]


for metric in summary_metrics:

    mean = (
        results_df[
            metric
        ].mean()
    )

    std = (
        results_df[
            metric
        ].std()
    )


    print(

        f"{metric:25s}: "
        f"{mean:.4f} ± {std:.4f}"

    )


# ============================================================
# POOLED OUT-OF-FOLD CONFUSION MATRIX
# ============================================================

pooled_cm = confusion_matrix(

    predictions_df[
        "label"
    ],

    predictions_df[
        "predicted_label"
    ],

    labels=[0, 1]
)


tn, fp, fn, tp = (
    pooled_cm.ravel()
)


print(
    "\n======================================"
)

print(
    "POOLED OUT-OF-FOLD CONFUSION MATRIX"
)

print(
    "======================================"
)


print(
    f"TN: {tn}   FP: {fp}"
)

print(
    f"FN: {fn}   TP: {tp}"
)


# ============================================================
# POOLED METRICS
# ============================================================

pooled_accuracy = (

    (tn + tp)
    /
    (tn + fp + fn + tp)

)


pooled_changed_recall = (

    tn
    /
    (tn + fp)

    if (tn + fp) > 0

    else 0

)


pooled_same_recall = (

    tp
    /
    (tp + fn)

    if (tp + fn) > 0

    else 0

)


pooled_balanced_accuracy = (

    pooled_changed_recall
    +
    pooled_same_recall

) / 2


pooled_precision = (

    tp
    /
    (tp + fp)

    if (tp + fp) > 0

    else 0

)


pooled_f1 = (

    2
    * pooled_precision
    * pooled_same_recall

    /
    (
        pooled_precision
        +
        pooled_same_recall
    )

    if (
        pooled_precision
        +
        pooled_same_recall
    ) > 0

    else 0

)


print(
    f"\nPooled accuracy:          "
    f"{pooled_accuracy:.4f}"
)

print(
    f"Pooled balanced accuracy: "
    f"{pooled_balanced_accuracy:.4f}"
)

print(
    f"Pooled precision:         "
    f"{pooled_precision:.4f}"
)

print(
    f"Pooled same recall:       "
    f"{pooled_same_recall:.4f}"
)

print(
    f"Pooled changed recall:    "
    f"{pooled_changed_recall:.4f}"
)

print(
    f"Pooled F1:                "
    f"{pooled_f1:.4f}"
)


# ============================================================
# ALPHA PER FOLD
# ============================================================

print(
    "\n======================================"
)

print(
    "SELECTED HYBRID WEIGHTS"
)

print(
    "======================================"
)


print(

    results_df[
        [
            "fold",
            "test_orders",
            "alpha_global",
            "alpha_patch",
            "threshold",
            "test_balanced_accuracy",
            "roc_auc",
        ]
    ].to_string(
        index=False
    )

)


# ============================================================
# SAVE LOCATIONS
# ============================================================

print(
    "\nSaved merged scores to:"
)

print(
    OUTPUT_MERGED
)


print(
    "\nSaved CV results to:"
)

print(
    OUTPUT_RESULTS
)


print(
    "\nSaved out-of-fold predictions to:"
)

print(
    OUTPUT_PREDICTIONS
)