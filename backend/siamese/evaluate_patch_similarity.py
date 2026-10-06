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

SIMILARITY_PATH = Path(
    "data/pair_patch_similarities.csv"
)

OUTPUT_PATH = Path(
    "data/patch_cross_validation_results.csv"
)

PREDICTIONS_PATH = Path(
    "data/patch_cv_predictions.csv"
)

N_FOLDS = 5


# ============================================================
# LOAD DATA
# ============================================================

df = pd.read_csv(
    SIMILARITY_PATH
)

print("Loaded patch similarity CSV")
print(f"Total pairs: {len(df)}")
print(f"Orders: {df['order_id'].nunique()}")


# ============================================================
# VALIDATE REQUIRED COLUMNS
# ============================================================

required_columns = {
    "order_id",
    "label",
    "patch_similarity"
}

missing = (
    required_columns
    - set(df.columns)
)

if missing:
    raise ValueError(
        f"Missing columns: {missing}"
    )


# ============================================================
# ORDER LIST
# ============================================================

orders = sorted(
    df["order_id"].unique()
)

print("\nOrders:")
print(orders)


# ============================================================
# CREATE 5 ORDER-WISE FOLDS
# ============================================================

# 10 orders / 5 folds
# = 2 test orders per fold

folds = np.array_split(
    np.array(orders),
    N_FOLDS
)


# ============================================================
# THRESHOLD SEARCH
# ============================================================

def find_best_threshold(train_df):

    y_true = (
        train_df["label"]
        .values
    )

    scores = (
        train_df[
            "patch_similarity"
        ]
        .values
    )

    # Search 1000 candidate thresholds
    thresholds = np.linspace(
        scores.min(),
        scores.max(),
        1000
    )

    best_threshold = None
    best_score = -1

    for threshold in thresholds:

        # Higher similarity
        # means same condition
        # therefore label = 1

        y_pred = (
            scores >= threshold
        ).astype(int)

        balanced_acc = (
            balanced_accuracy_score(
                y_true,
                y_pred
            )
        )

        if balanced_acc > best_score:

            best_score = (
                balanced_acc
            )

            best_threshold = (
                threshold
            )

    return (
        best_threshold,
        best_score
    )


# ============================================================
# STORAGE
# ============================================================

results = []

all_predictions = []


# ============================================================
# CROSS VALIDATION
# ============================================================

print("\n======================================")
print("PATCH ORDER-WISE CROSS VALIDATION")
print("======================================")


for fold_number, test_orders in enumerate(
    folds,
    start=1
):

    test_orders = [
        str(x)
        for x in test_orders
    ]

    # --------------------------------------------------------
    # TRAIN / TEST SPLIT BY ORDER
    # --------------------------------------------------------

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
        f"\nFold {fold_number}"
    )

    print(
        "------------------------------"
    )

    print(
        "Train orders:",
        sorted(
            train_df[
                "order_id"
            ].unique()
        )
    )

    print(
        "Test orders:",
        test_orders
    )


    # ========================================================
    # SELECT THRESHOLD USING TRAIN ORDERS ONLY
    # ========================================================

    threshold, train_bal_acc = (
        find_best_threshold(
            train_df
        )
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
    # TEST ON UNSEEN ORDERS
    # ========================================================

    y_true = (
        test_df[
            "label"
        ].values
    )

    scores = (
        test_df[
            "patch_similarity"
        ].values
    )

    y_pred = (
        scores >= threshold
    ).astype(int)


    # ========================================================
    # STANDARD METRICS
    # ========================================================

    accuracy = (
        accuracy_score(
            y_true,
            y_pred
        )
    )

    balanced_acc = (
        balanced_accuracy_score(
            y_true,
            y_pred
        )
    )

    precision = (
        precision_score(
            y_true,
            y_pred,
            zero_division=0
        )
    )

    recall_same = (
        recall_score(
            y_true,
            y_pred,
            pos_label=1,
            zero_division=0
        )
    )

    f1 = (
        f1_score(
            y_true,
            y_pred,
            zero_division=0
        )
    )

    auc = (
        roc_auc_score(
            y_true,
            scores
        )
    )


    # ========================================================
    # CONFUSION MATRIX
    # ========================================================

    cm = confusion_matrix(
        y_true,
        y_pred,
        labels=[0, 1]
    )

    tn, fp, fn, tp = (
        cm.ravel()
    )


    # ========================================================
    # CHANGED / TAMPERING RECALL
    #
    # label 0 = changed
    #
    # TN = changed pair correctly detected
    # FP = changed pair incorrectly predicted same
    #
    # changed recall = TN / (TN + FP)
    # ========================================================

    changed_recall = (
        tn / (tn + fp)
        if (tn + fp) > 0
        else 0
    )


    # ========================================================
    # PRINT RESULTS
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
        f"{recall_same:.4f}"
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


    print("\nConfusion Matrix")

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

        "threshold":
            threshold,

        "train_balanced_accuracy":
            train_bal_acc,

        "test_accuracy":
            accuracy,

        "test_balanced_accuracy":
            balanced_acc,

        "precision":
            precision,

        "same_recall":
            recall_same,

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
            tp
    })


    # ========================================================
    # SAVE INDIVIDUAL TEST PREDICTIONS
    # ========================================================

    fold_predictions = (
        test_df.copy()
    )

    fold_predictions[
        "fold"
    ] = fold_number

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
# RESULTS DATAFRAME
# ============================================================

results_df = (
    pd.DataFrame(
        results
    )
)


# ============================================================
# SAVE FOLD RESULTS
# ============================================================

results_df.to_csv(
    OUTPUT_PATH,
    index=False
)


# ============================================================
# SAVE OUT-OF-FOLD PREDICTIONS
# ============================================================

predictions_df = pd.concat(
    all_predictions,
    ignore_index=True
)

predictions_df.to_csv(
    PREDICTIONS_PATH,
    index=False
)


# ============================================================
# SUMMARY
# ============================================================

print("\n======================================")
print("PATCH CROSS VALIDATION SUMMARY")
print("======================================")


metrics = [

    "threshold",

    "test_accuracy",

    "test_balanced_accuracy",

    "precision",

    "same_recall",

    "changed_recall",

    "f1",

    "roc_auc"
]


for metric in metrics:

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

print("\n======================================")
print("POOLED OUT-OF-FOLD CONFUSION MATRIX")
print("======================================")

print(
    f"TN: {tn}   FP: {fp}"
)

print(
    f"FN: {fn}   TP: {tp}"
)


# ============================================================
# POOLED CHANGED RECALL
# ============================================================

pooled_changed_recall = (
    tn / (tn + fp)
    if (tn + fp) > 0
    else 0
)

print(
    f"\nPooled changed recall: "
    f"{pooled_changed_recall:.4f}"
)


print("\nSaved fold results to:")
print(
    OUTPUT_PATH
)

print("\nSaved predictions to:")
print(
    PREDICTIONS_PATH
)