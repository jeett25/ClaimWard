"""Step 5: fit the verifier, measure it honestly, and write hybrid_config.json.

The three similarities are combined by a logistic regression (standardised
inputs, balanced class weights). With 3 inputs and a few hundred pairs there is
little room to overfit, unlike training a network on 10 orders.

Measurement is leave-one-order-out: each order is scored by a model fitted on
the other orders only, so every number below is for a package the model never
saw -- which is the real situation in the app.

The decision threshold is then picked on those held-out probabilities: the best
balanced accuracy among thresholds that still catch at least
MIN_CHANGED_RECALL of the changed packages. Because the threshold is chosen on
the same held-out scores it is reported on, the thresholded metrics run slightly
optimistic; the AUC does not depend on a threshold and is the fairer headline.

Finally the model is refitted on all orders and saved for the app.

    python backend/siamese/step5_fit.py
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from package_verifier import (
    CONFIG_PATH,
    CONFIG_VERSION,
    CV_PREDICTIONS_PATH,
    CV_RESULTS_PATH,
    FEATURE_NAMES,
    IMAGE_SIZE,
    MODEL_NAME,
    SCORES_PATH,
    WORST_FRACTION,
)

# Share of changed packages the verifier must catch. Missing a tampered package
# is the costly error, so this is held fixed and the rest is optimised.
MIN_CHANGED_RECALL = 0.80


def make_model():
    return make_pipeline(
        StandardScaler(),
        LogisticRegression(class_weight="balanced", max_iter=1000),
    )


def metrics_at(y_true, p_same, threshold) -> dict:
    """label 1 = same condition, 0 = changed; predict same when p >= threshold."""
    pred = (p_same >= threshold).astype(int)
    tn = int(np.sum((y_true == 0) & (pred == 0)))   # changed, caught
    fp = int(np.sum((y_true == 0) & (pred == 1)))   # changed, missed
    fn = int(np.sum((y_true == 1) & (pred == 0)))   # same, wrongly flagged
    tp = int(np.sum((y_true == 1) & (pred == 1)))   # same, passed
    changed_recall = tn / (tn + fp) if tn + fp else 0.0
    same_recall = tp / (tp + fn) if tp + fn else 0.0
    return {
        "changed_recall": changed_recall,
        "same_recall": same_recall,
        "balanced_accuracy": (changed_recall + same_recall) / 2,
        "changed_precision": tn / (tn + fn) if tn + fn else 0.0,
        "tn": tn, "fp": fp, "fn": fn, "tp": tp,
    }


def choose_threshold(y_true, p_same) -> float:
    # Every distinct probability is a candidate, plus one above them all
    # (flag everything), which always satisfies the recall floor.
    candidates = np.append(np.unique(p_same), 1.0 + 1e-9)
    best_t, best_key = None, None
    for t in candidates:
        m = metrics_at(y_true, p_same, t)
        if m["changed_recall"] < MIN_CHANGED_RECALL:
            continue
        key = (round(m["balanced_accuracy"], 9), m["same_recall"])
        if best_key is None or key > best_key:
            best_t, best_key = float(t), key
    return best_t


def main() -> None:
    if not SCORES_PATH.is_file():
        raise SystemExit(f"{SCORES_PATH} not found. Run step4_scores.py first.")
    df = pd.read_csv(SCORES_PATH)
    missing = set(FEATURE_NAMES) - set(df.columns)
    if missing:
        raise SystemExit(f"{SCORES_PATH.name} lacks {missing}. Re-run step4_scores.py.")

    X = df[FEATURE_NAMES].to_numpy(dtype=float)
    y = df["label"].to_numpy(dtype=int)
    orders = df["order_id"].to_numpy()
    unique_orders = sorted(set(orders))
    if len(unique_orders) < 3:
        raise SystemExit("Need at least 3 orders to cross-validate.")

    print(f"Pairs: {len(df)}  (same {int(y.sum())}, changed {int((y == 0).sum())})  "
          f"Orders: {len(unique_orders)}")

    # ─── Leave-one-order-out ───
    oof = np.zeros(len(df))
    for order in unique_orders:
        test = orders == order
        model = make_model().fit(X[~test], y[~test])
        oof[test] = model.predict_proba(X[test])[:, 1]

    threshold = choose_threshold(y, oof)
    overall = metrics_at(y, oof, threshold)
    overall["auc"] = float(roc_auc_score(y, oof))

    per_order = []
    for order in unique_orders:
        m = orders == order
        row = {"order_id": order, "auc": roc_auc_score(y[m], oof[m])}
        row.update(metrics_at(y[m], oof[m], threshold))
        per_order.append(row)
    per_order = pd.DataFrame(per_order)

    print("\n" + "=" * 60)
    print("LEAVE-ONE-ORDER-OUT RESULTS (packages the model never saw)")
    print("=" * 60)
    print(f"AUC:                {overall['auc']:.3f}")
    for name in FEATURE_NAMES:
        print(f"  vs {name:18s} alone  {roc_auc_score(y, df[name]):.3f}")
    print(f"\nAt threshold {threshold:.3f} (changed recall >= {MIN_CHANGED_RECALL:.0%}):")
    print(f"  changed packages caught      {overall['changed_recall']:.1%}")
    print(f"  untouched packages passed    {overall['same_recall']:.1%}")
    print(f"  balanced accuracy            {overall['balanced_accuracy']:.3f}")
    print(f"  flags that were real changes {overall['changed_precision']:.1%}")
    print(f"  confusion: caught {overall['tn']}, missed {overall['fp']}, "
          f"false alarms {overall['fn']}, passed {overall['tp']}")

    print("\nPer order:")
    print(per_order[["order_id", "auc", "changed_recall", "same_recall",
                     "balanced_accuracy"]].round(3).to_string(index=False))
    weak = per_order[per_order["auc"] < 0.6]["order_id"].tolist()
    if weak:
        print(f"\nOrders near chance (AUC < 0.6): {weak}. Look at their photos: very "
              f"different angles or backgrounds between shots are the usual cause.")

    out = df[["pair_id", "order_id", "image1_id", "image2_id", "pair_type", "label"]].copy()
    out["p_same_cv"] = oof
    out["predicted_label"] = (oof >= threshold).astype(int)
    out.to_csv(CV_PREDICTIONS_PATH, index=False)
    per_order.to_csv(CV_RESULTS_PATH, index=False)

    # ─── Final model on every order ───
    final = make_model().fit(X, y)
    scaler, logreg = final.named_steps["standardscaler"], final.named_steps["logisticregression"]

    config = {
        "version": CONFIG_VERSION,
        "model": MODEL_NAME,
        "image_size": IMAGE_SIZE,
        "worst_fraction": WORST_FRACTION,
        "features": FEATURE_NAMES,
        "feature_mean": scaler.mean_.tolist(),
        "feature_std": scaler.scale_.tolist(),
        "coef": logreg.coef_[0].tolist(),
        "intercept": float(logreg.intercept_[0]),
        "threshold": threshold,
        "decision_rule": "P(same condition) >= threshold -> same condition",
        "min_changed_recall": MIN_CHANGED_RECALL,
        "cv": {
            "method": "leave-one-order-out",
            "orders": len(unique_orders),
            "pairs": len(df),
            **overall,
        },
    }
    CONFIG_PATH.write_text(json.dumps(config, indent=4), encoding="utf-8")

    print("\nFinal weights (on standardised similarities; larger = more say):")
    for name, coef in zip(FEATURE_NAMES, config["coef"]):
        print(f"  {name:18s} {coef:+.3f}")
    print(f"\nSaved {CONFIG_PATH}")
    print(f"      {CV_PREDICTIONS_PATH}\n      {CV_RESULTS_PATH}")
    print("\nRestart the Streamlit app to use the new verifier.")


if __name__ == "__main__":
    main()
