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

GLOBAL_PATH = Path("data/pair_similarities.csv")
PATCH_PATH = Path("data/pair_patch_similarities.csv")

OUTPUT_RESULTS = Path(
    "data/hybrid_cost_sensitive_results.csv"
)

OUTPUT_PREDICTIONS = Path(
    "data/hybrid_cost_sensitive_predictions.csv"
)

N_FOLDS = 5

ALPHAS = np.linspace(
    0.0,
    1.0,
    21
)

N_THRESHOLDS = 1000


# Minimum required changed/tampering recall
MIN_CHANGED_RECALL = 0.80


# ============================================================
# LOAD DATA
# ============================================================

print("Loading global scores...")
global_df = pd.read_csv(GLOBAL_PATH)

print("Loading patch scores...")
patch_df = pd.read_csv(PATCH_PATH)


patch_small = patch_df[
    [
        "pair_id",
        "patch_similarity"
    ]
]


df = global_df.merge(
    patch_small,
    on="pair_id",
    how="inner",
    validate="one_to_one"
)


print(f"Total merged pairs: {len(df)}")


# ============================================================
# ORDERS / FOLDS
# ============================================================

orders = sorted(
    df["order_id"].unique()
)

folds = np.array_split(
    np.array(orders),
    N_FOLDS
)


# ============================================================
# STANDARDIZATION
# ============================================================

def standardize(
    train_values,
    test_values
):

    mean = train_values.mean()
    std = train_values.std()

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
        test_scaled
    )


# ============================================================
# CHANGED RECALL
# ============================================================

def get_changed_recall(
    y_true,
    y_pred
):

    cm = confusion_matrix(
        y_true,
        y_pred,
        labels=[0, 1]
    )

    tn, fp, fn, tp = cm.ravel()

    if (tn + fp) == 0:
        return 0.0

    return tn / (tn + fp)


# ============================================================
# COST-SENSITIVE SEARCH
# ============================================================

def find_best_alpha_threshold(
    y_train,
    global_train,
    patch_train
):

    best = None

    for alpha in ALPHAS:

        hybrid = (
            alpha * global_train
            +
            (1.0 - alpha) * patch_train
        )


        thresholds = np.linspace(
            hybrid.min(),
            hybrid.max(),
            N_THRESHOLDS
        )


        for threshold in thresholds:

            y_pred = (
                hybrid >= threshold
            ).astype(int)


            changed_recall = (
                get_changed_recall(
                    y_train,
                    y_pred
                )
            )


            same_recall = recall_score(
                y_train,
                y_pred,
                pos_label=1,
                zero_division=0
            )


            balanced_acc = (
                balanced_accuracy_score(
                    y_train,
                    y_pred
                )
            )


            f1 = f1_score(
                y_train,
                y_pred,
                zero_division=0
            )


            # ------------------------------------------------
            # REQUIRE CHANGE RECALL >= 80%
            # ------------------------------------------------

            if (
                changed_recall
                >= MIN_CHANGED_RECALL
            ):

                # Among valid candidates:
                # maximize balanced accuracy first,
                # then F1

                candidate = {
                    "alpha":
                        alpha,

                    "threshold":
                        threshold,

                    "changed_recall":
                        changed_recall,

                    "same_recall":
                        same_recall,

                    "balanced_accuracy":
                        balanced_acc,

                    "f1":
                        f1,
                }


                if best is None:

                    best = candidate

                else:

                    if (
                        candidate[
                            "balanced_accuracy"
                        ]
                        >
                        best[
                            "balanced_accuracy"
                        ]
                    ):

                        best = candidate

                    elif (
                        candidate[
                            "balanced_accuracy"
                        ]
                        ==
                        best[
                            "balanced_accuracy"
                        ]
                        and
                        candidate["f1"]
                        >
                        best["f1"]
                    ):

                        best = candidate


    # ========================================================
    # FALLBACK
    #
    # In case no candidate reaches 80% changed recall
    # ========================================================

    if best is None:

        print(
            "WARNING: No candidate reached "
            f"{MIN_CHANGED_RECALL:.0%} changed recall."
        )

        print(
            "Using candidate with highest "
            "changed recall instead."
        )


        for alpha in ALPHAS:

            hybrid = (
                alpha * global_train
                +
                (1.0 - alpha)
                * patch_train
            )


            thresholds = np.linspace(
                hybrid.min(),
                hybrid.max(),
                N_THRESHOLDS
            )


            for threshold in thresholds:

                y_pred = (
                    hybrid >= threshold
                ).astype(int)


                changed_recall = (
                    get_changed_recall(
                        y_train,
                        y_pred
                    )
                )


                balanced_acc = (
                    balanced_accuracy_score(
                        y_train,
                        y_pred
                    )
                )


                candidate = {

                    "alpha":
                        alpha,

                    "threshold":
                        threshold,

                    "changed_recall":
                        changed_recall,

                    "balanced_accuracy":
                        balanced_acc,
                }


                if best is None:

                    best = candidate

                elif (
                    candidate[
                        "changed_recall"
                    ]
                    >
                    best[
                        "changed_recall"
                    ]
                ):

                    best = candidate


    return best


# ============================================================
# STORAGE
# ============================================================

results = []
all_predictions = []


# ============================================================
# CROSS VALIDATION
# ============================================================

print("\n======================================")
print("COST-SENSITIVE HYBRID EVALUATION")
print("======================================")

print(
    f"Minimum training changed recall: "
    f"{MIN_CHANGED_RECALL:.0%}"
)


for fold_num, test_orders in enumerate(
    folds,
    start=1
):

    test_orders = [
        str(x)
        for x in test_orders
    ]


    train_df = df[
        ~df["order_id"].isin(
            test_orders
        )
    ].copy()

    test_df = df[
        df["order_id"].isin(
            test_orders
        )
    ].copy()


    print(
        f"\nFold {fold_num}"
    )

    print(
        "--------------------------------------"
    )

    print(
        "Test orders:",
        test_orders
    )


    # ========================================================
    # LABELS
    # ========================================================

    y_train = train_df[
        "label"
    ].values

    y_test = test_df[
        "label"
    ].values


    # ========================================================
    # GLOBAL SCORES
    # ========================================================

    global_train_raw = train_df[
        "cosine_similarity"
    ].values

    global_test_raw = test_df[
        "cosine_similarity"
    ].values


    # ========================================================
    # PATCH SCORES
    # ========================================================

    patch_train_raw = train_df[
        "patch_similarity"
    ].values

    patch_test_raw = test_df[
        "patch_similarity"
    ].values


    # ========================================================
    # STANDARDIZE USING TRAINING DATA ONLY
    # ========================================================

    global_train, global_test = (
        standardize(
            global_train_raw,
            global_test_raw
        )
    )

    patch_train, patch_test = (
        standardize(
            patch_train_raw,
            patch_test_raw
        )
    )


    # ========================================================
    # FIND COST-SENSITIVE PARAMETERS
    # ========================================================

    best = find_best_alpha_threshold(
        y_train,
        global_train,
        patch_train
    )


    alpha = best["alpha"]
    threshold = best["threshold"]


    print(
        f"Selected alpha: "
        f"{alpha:.2f}"
    )

    print(
        f"Global weight: "
        f"{alpha:.2f}"
    )

    print(
        f"Patch weight:  "
        f"{1-alpha:.2f}"
    )

    print(
        f"Threshold: "
        f"{threshold:.4f}"
    )

    print(
        f"Train changed recall: "
        f"{best['changed_recall']:.4f}"
    )

    print(
        f"Train balanced accuracy: "
        f"{best['balanced_accuracy']:.4f}"
    )


    # ========================================================
    # TEST HYBRID SCORE
    # ========================================================

    hybrid_test = (
        alpha * global_test
        +
        (1.0-alpha) * patch_test
    )


    y_pred = (
        hybrid_test >= threshold
    ).astype(int)


    # ========================================================
    # TEST METRICS
    # ========================================================

    accuracy = accuracy_score(
        y_test,
        y_pred
    )

    balanced_acc = (
        balanced_accuracy_score(
            y_test,
            y_pred
        )
    )

    precision = precision_score(
        y_test,
        y_pred,
        zero_division=0
    )

    same_recall = recall_score(
        y_test,
        y_pred,
        pos_label=1,
        zero_division=0
    )

    changed_recall = (
        get_changed_recall(
            y_test,
            y_pred
        )
    )

    f1 = f1_score(
        y_test,
        y_pred,
        zero_division=0
    )

    auc = roc_auc_score(
        y_test,
        hybrid_test
    )


    cm = confusion_matrix(
        y_test,
        y_pred,
        labels=[0, 1]
    )

    tn, fp, fn, tp = cm.ravel()


    # ========================================================
    # PRINT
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
        f"TN: {tn}   FP: {fp}"
    )

    print(
        f"FN: {fn}   TP: {tp}"
    )


    # ========================================================
    # STORE RESULT
    # ========================================================

    results.append({

        "fold":
            fold_num,

        "test_orders":
            ",".join(test_orders),

        "alpha_global":
            alpha,

        "alpha_patch":
            1.0-alpha,

        "threshold":
            threshold,

        "train_changed_recall":
            best["changed_recall"],

        "train_balanced_accuracy":
            best["balanced_accuracy"],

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
    # SAVE PREDICTIONS
    # ========================================================

    fold_pred = test_df.copy()

    fold_pred[
        "fold"
    ] = fold_num

    fold_pred[
        "alpha_global"
    ] = alpha

    fold_pred[
        "alpha_patch"
    ] = 1.0-alpha

    fold_pred[
        "hybrid_score"
    ] = hybrid_test

    fold_pred[
        "threshold"
    ] = threshold

    fold_pred[
        "predicted_label"
    ] = y_pred

    fold_pred[
        "correct"
    ] = (
        fold_pred["label"]
        ==
        fold_pred["predicted_label"]
    ).astype(int)


    all_predictions.append(
        fold_pred
    )


# ============================================================
# SAVE
# ============================================================

results_df = pd.DataFrame(
    results
)

pred_df = pd.concat(
    all_predictions,
    ignore_index=True
)


results_df.to_csv(
    OUTPUT_RESULTS,
    index=False
)

pred_df.to_csv(
    OUTPUT_PREDICTIONS,
    index=False
)


# ============================================================
# SUMMARY
# ============================================================

print("\n======================================")
print("COST-SENSITIVE SUMMARY")
print("======================================")


metrics = [

    "alpha_global",

    "alpha_patch",

    "test_accuracy",

    "test_balanced_accuracy",

    "precision",

    "same_recall",

    "changed_recall",

    "f1",

    "roc_auc",
]


for metric in metrics:

    mean = results_df[
        metric
    ].mean()

    std = results_df[
        metric
    ].std()

    print(
        f"{metric:25s}: "
        f"{mean:.4f} ± {std:.4f}"
    )


# ============================================================
# POOLED CONFUSION MATRIX
# ============================================================

cm = confusion_matrix(
    pred_df["label"],
    pred_df["predicted_label"],
    labels=[0, 1]
)

tn, fp, fn, tp = cm.ravel()


print("\n======================================")
print("POOLED CONFUSION MATRIX")
print("======================================")


print(
    f"TN: {tn}   FP: {fp}"
)

print(
    f"FN: {fn}   TP: {tp}"
)


pooled_changed_recall = (
    tn / (tn + fp)
)

pooled_same_recall = (
    tp / (tp + fn)
)

pooled_balanced_accuracy = (
    pooled_changed_recall
    +
    pooled_same_recall
) / 2


print(
    f"\nPooled changed recall: "
    f"{pooled_changed_recall:.4f}"
)

print(
    f"Pooled same recall: "
    f"{pooled_same_recall:.4f}"
)

print(
    f"Pooled balanced accuracy: "
    f"{pooled_balanced_accuracy:.4f}"
)


print("\nSaved:")
print(OUTPUT_RESULTS)
print(OUTPUT_PREDICTIONS)