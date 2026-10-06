from pathlib import Path

import numpy as np
import pandas as pd

from sklearn.metrics import (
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

SIMILARITY_PATH = Path("data/pair_similarities.csv")

N_FOLDS = 5

# ============================================================
# LOAD DATA
# ============================================================

df = pd.read_csv(SIMILARITY_PATH)

print("Loaded similarity CSV")
print(f"Total pairs: {len(df)}")
print(f"Orders: {df['order_id'].nunique()}")

required_columns = {
    "order_id",
    "label",
    "cosine_similarity"
}

missing = required_columns - set(df.columns)

if missing:
    raise ValueError(
        f"Missing columns: {missing}"
    )

# ============================================================
# ORDER LIST
# ============================================================

orders = sorted(df["order_id"].unique())

print("\nOrders:")
print(orders)

if len(orders) != 10:
    print(
        f"\nWARNING: Expected 10 orders, found {len(orders)}"
    )

# ============================================================
# CREATE ORDER-WISE FOLDS
# ============================================================

# With 10 orders and 5 folds:
# each fold tests on 2 complete orders.

folds = np.array_split(
    np.array(orders),
    N_FOLDS
)

# ============================================================
# THRESHOLD SEARCH
# ============================================================

def find_best_threshold(train_df):

    y_true = train_df["label"].values
    scores = train_df["cosine_similarity"].values

    # Search through possible thresholds
    thresholds = np.linspace(
        scores.min(),
        scores.max(),
        1000
    )

    best_threshold = None
    best_balanced_accuracy = -1

    for threshold in thresholds:

        # Higher similarity = same condition = label 1
        y_pred = (
            scores >= threshold
        ).astype(int)

        score = balanced_accuracy_score(
            y_true,
            y_pred
        )

        if score > best_balanced_accuracy:

            best_balanced_accuracy = score
            best_threshold = threshold

    return (
        best_threshold,
        best_balanced_accuracy
    )

# ============================================================
# CROSS VALIDATION
# ============================================================

results = []

print("\n======================================")
print("ORDER-WISE CROSS VALIDATION")
print("======================================")

for fold_number, test_orders in enumerate(
    folds,
    start=1
):

    test_orders = list(test_orders)

    train_df = df[
        ~df["order_id"].isin(test_orders)
    ].copy()

    test_df = df[
        df["order_id"].isin(test_orders)
    ].copy()

    print(f"\nFold {fold_number}")
    print("------------------------------")

    print(
        "Train orders:",
        sorted(train_df["order_id"].unique())
    )

    print(
        "Test orders:",
        test_orders
    )

    # --------------------------------------------------------
    # FIND THRESHOLD USING ONLY TRAIN ORDERS
    # --------------------------------------------------------

    threshold, train_bal_acc = find_best_threshold(
        train_df
    )

    print(
        f"Selected threshold: {threshold:.4f}"
    )

    print(
        f"Training balanced accuracy: "
        f"{train_bal_acc:.4f}"
    )

    # --------------------------------------------------------
    # TEST ON UNSEEN ORDERS
    # --------------------------------------------------------

    y_true = test_df["label"].values
    scores = test_df[
        "cosine_similarity"
    ].values

    y_pred = (
        scores >= threshold
    ).astype(int)

    # --------------------------------------------------------
    # METRICS
    # --------------------------------------------------------

    balanced_acc = balanced_accuracy_score(
        y_true,
        y_pred
    )

    precision = precision_score(
        y_true,
        y_pred,
        zero_division=0
    )

    recall = recall_score(
        y_true,
        y_pred,
        zero_division=0
    )

    f1 = f1_score(
        y_true,
        y_pred,
        zero_division=0
    )

    auc = roc_auc_score(
        y_true,
        scores
    )

    cm = confusion_matrix(
        y_true,
        y_pred,
        labels=[0, 1]
    )

    tn, fp, fn, tp = cm.ravel()

    print(
        f"Balanced accuracy: {balanced_acc:.4f}"
    )

    print(
        f"Precision:         {precision:.4f}"
    )

    print(
        f"Recall:            {recall:.4f}"
    )

    print(
        f"F1:                {f1:.4f}"
    )

    print(
        f"ROC-AUC:           {auc:.4f}"
    )

    print("\nConfusion Matrix")

    print(
        f"TN: {tn}   FP: {fp}"
    )

    print(
        f"FN: {fn}   TP: {tp}"
    )

    results.append({
        "fold": fold_number,

        "test_orders":
            ",".join(test_orders),

        "threshold":
            threshold,

        "train_balanced_accuracy":
            train_bal_acc,

        "test_balanced_accuracy":
            balanced_acc,

        "precision":
            precision,

        "recall":
            recall,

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

# ============================================================
# RESULTS DATAFRAME
# ============================================================

results_df = pd.DataFrame(results)

# ============================================================
# SAVE RESULTS
# ============================================================

output_path = Path(
    "data/cross_validation_results.csv"
)

results_df.to_csv(
    output_path,
    index=False
)

# ============================================================
# SUMMARY
# ============================================================

print("\n======================================")
print("CROSS VALIDATION SUMMARY")
print("======================================")

metrics = [
    "threshold",
    "test_balanced_accuracy",
    "precision",
    "recall",
    "f1",
    "roc_auc"
]

for metric in metrics:

    mean = results_df[metric].mean()
    std = results_df[metric].std()

    print(
        f"{metric:25s}: "
        f"{mean:.4f} ± {std:.4f}"
    )

print("\nSaved to:")
print(output_path)