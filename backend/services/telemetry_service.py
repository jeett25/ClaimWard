"""Aggregates over telemetry the system has always recorded but never read.

`model_inference_results` has carried `duration_ms`, `confidence`, `status` and
`error_message` for every model run since the system was built. Nothing ever
queried it in aggregate, so questions like *"did latency regress when we
changed model?"* had no answer despite the data being right there. That is what
this module is: a read, not new instrumentation.

Two concrete questions it exists to answer.

**Did the foreign-object swap actually make things faster?** Phase 4 replaced a
768px model with a 512px one and measured it 2.15x faster on the bench. Bench
numbers are not production numbers, and `latency_by_model` is how the claim
gets checked against real traffic.

**Where should `conf_high` sit?** `MODEL_SELECTION.md` section 6 records that
the 0.65 threshold was never tuned against a measured distribution -- it was
chosen and then never revisited. `confidence_histogram` is that distribution.
A threshold above the bulk of a model's confidences cannot fire, and for the
foreign-object detector that is the difference between catching contamination
and sending it to manual review.

## On percentiles

p50 and p95 are computed in Python from the fetched durations rather than in
SQL. `percentile_cont` is Postgres-only and SQLite is the local and test
database, so a SQL version would mean two code paths and a metric that differs
between environments -- the worst outcome for a number meant to be compared
over time. The row count here is bounded by complaint volume, not request
volume: one row per model per complaint attempt.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.models.entities import (
    Complaint,
    ComplaintConversation,
    ComplaintDecision,
    ModelInferenceResult,
    RefundTransaction,
)

# Windows offered to the caller. Deliberately a fixed set rather than an
# arbitrary number of hours: a chart whose window the reader chooses freely is
# a chart nobody can compare with last week's.
WINDOWS: Dict[str, Optional[timedelta]] = {
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "all": None,
}
DEFAULT_WINDOW = "7d"

# Confidence buckets of 0.1. The boundaries matter: CONFIDENCE_THRESHOLD_HIGH
# (0.65) and _LOW (0.35) fall inside the 0.6-0.7 and 0.3-0.4 buckets, so the
# histogram shows how much mass sits either side of each.
_BUCKETS = [(i / 10, (i + 1) / 10) for i in range(10)]


def resolve_window(window: Optional[str]) -> tuple[str, Optional[datetime]]:
    """Map a window name to a cutoff. Unknown names fall back rather than 400.

    A dashboard that errors on a stale bookmark is worse than one that shows
    the default and says which window it used.
    """
    name = (window or DEFAULT_WINDOW).strip().lower()
    if name not in WINDOWS:
        name = DEFAULT_WINDOW
    delta = WINDOWS[name]
    return name, (datetime.utcnow() - delta) if delta else None


def _percentile(sorted_values: List[float], fraction: float) -> Optional[float]:
    """Nearest-rank percentile. None for an empty series, never 0.0.

    The distinction matters: 0.0 ms would read as "instant" on a chart, and
    "no data" is not a measurement.
    """
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return round(sorted_values[0], 2)
    rank = max(0, min(len(sorted_values) - 1,
                      int(math.ceil(fraction * len(sorted_values))) - 1))
    return round(sorted_values[rank], 2)


def latency_by_model(db: Session, since: Optional[datetime]) -> List[Dict[str, Any]]:
    """Per-model runs, failure rate, latency percentiles and mean confidence."""
    query = db.query(
        ModelInferenceResult.model_name,
        ModelInferenceResult.model_version,
        ModelInferenceResult.status,
        ModelInferenceResult.duration_ms,
        ModelInferenceResult.confidence,
    )
    if since is not None:
        query = query.filter(ModelInferenceResult.created_at >= since)

    grouped: Dict[tuple, Dict[str, Any]] = {}
    for name, version, status, duration_ms, confidence in query:
        key = (name, version)
        bucket = grouped.setdefault(key, {
            "model_name": name,
            "model_version": version,
            "runs": 0,
            "failures": 0,
            "durations": [],
            "confidences": [],
        })
        bucket["runs"] += 1
        if status != "SUCCESS":
            bucket["failures"] += 1
            # A failed run records duration_ms 0.0 by convention
            # (`verification_pipeline._failed_run`). Including those zeros
            # would drag p50 toward nothing and make a broken model look fast.
            continue
        if duration_ms is not None:
            bucket["durations"].append(float(duration_ms))
        if confidence is not None:
            bucket["confidences"].append(float(confidence))

    rows = []
    for bucket in grouped.values():
        durations = sorted(bucket["durations"])
        confidences = bucket["confidences"]
        rows.append({
            "model_name": bucket["model_name"],
            "model_version": bucket["model_version"],
            "runs": bucket["runs"],
            "failures": bucket["failures"],
            "failure_rate": round(bucket["failures"] / bucket["runs"], 4) if bucket["runs"] else 0.0,
            "p50_ms": _percentile(durations, 0.50),
            "p95_ms": _percentile(durations, 0.95),
            "max_ms": round(durations[-1], 2) if durations else None,
            "mean_confidence": round(sum(confidences) / len(confidences), 4) if confidences else None,
        })
    rows.sort(key=lambda r: (-r["runs"], r["model_name"]))
    return rows


def confidence_histogram(db: Session, since: Optional[datetime]) -> List[Dict[str, Any]]:
    """Confidence distribution per model, in 0.1 buckets, successes only.

    Read this against the two thresholds in `settings_service`: a model whose
    mass sits below CONFIDENCE_THRESHOLD_HIGH can never produce an automatic
    approval, however good its mAP looks.
    """
    query = db.query(
        ModelInferenceResult.model_name,
        ModelInferenceResult.confidence,
    ).filter(ModelInferenceResult.status == "SUCCESS")
    if since is not None:
        query = query.filter(ModelInferenceResult.created_at >= since)

    counts: Dict[str, List[int]] = {}
    for name, confidence in query:
        if confidence is None:
            continue
        value = float(confidence)
        # Clamp rather than drop: a 1.0 belongs in the top bucket, and
        # min() keeps it out of an eleventh one.
        index = min(int(value * 10), 9)
        counts.setdefault(name, [0] * 10)[index] += 1

    out = []
    for name, buckets in sorted(counts.items()):
        total = sum(buckets)
        out.append({
            "model_name": name,
            "total": total,
            "buckets": [
                {
                    "from": low, "to": high, "count": count,
                    "fraction": round(count / total, 4) if total else 0.0,
                }
                for (low, high), count in zip(_BUCKETS, buckets)
            ],
        })
    return out


def verdict_mix(db: Session, since: Optional[datetime]) -> Dict[str, int]:
    """How many complaints landed on each verdict in the window.

    The operative number is the MANUAL_REVIEW share: it is the system's own
    admission that it could not decide, and it is the cost the automation was
    supposed to remove.
    """
    query = db.query(ComplaintDecision.decision, func.count(ComplaintDecision.id))
    if since is not None:
        query = query.filter(ComplaintDecision.decided_at >= since)
    return {decision: count for decision, count in query.group_by(ComplaintDecision.decision)}


def llm_routing_mix(db: Session, since: Optional[datetime]) -> Dict[str, Any]:
    """LLM vs deterministic-fallback routing share.

    Already derivable from `complaint_conversations.llm_routing` -- no new
    capture needed, which is why this sits in step 2 rather than step 3. The
    fallback rate is the circuit breaker's track record: the deterministic path
    is correct but blunter, so a rising share means the assistant is quietly
    degrading while every complaint still completes.

    Counted in Python, not with GROUP BY: `llm_routing` is a JSON column, and
    JSON extraction differs between SQLite and Postgres. A metric that is
    computed differently in test and in production is not a metric.
    """
    query = db.query(
        ComplaintConversation.llm_routing,
        ComplaintConversation.llm_model,
    )
    if since is not None:
        query = query.filter(ComplaintConversation.created_at >= since)

    counts: Dict[str, int] = {}
    errors = 0
    models: Dict[str, int] = {}
    prompt_tokens = completion_tokens = 0
    cost_total = 0.0
    priced = 0
    latencies: List[float] = []

    for routing, llm_model in query:
        source = "none"
        if isinstance(routing, dict):
            source = routing.get("source") or "none"
            if routing.get("error"):
                errors += 1
            prompt_tokens += int(routing.get("prompt_tokens") or 0)
            completion_tokens += int(routing.get("completion_tokens") or 0)
            # Counted separately from the conversation total: cost is None
            # until the rates are configured, and averaging over conversations
            # that have no price would understate the ones that do.
            cost = routing.get("cost_usd")
            if cost is not None:
                cost_total += float(cost)
                priced += 1
            latency = routing.get("latency_ms")
            if latency is not None:
                latencies.append(float(latency))
        counts[source] = counts.get(source, 0) + 1
        if llm_model:
            models[llm_model] = models.get(llm_model, 0) + 1

    decided = sum(v for k, v in counts.items() if k != "none")
    fallback = counts.get("fallback", 0)
    latencies.sort()
    total_tokens = prompt_tokens + completion_tokens
    return {
        "by_source": counts,
        "models": models,
        "decided": decided,
        "fallback": fallback,
        # None rather than 0.0 when nothing was routed: "no conversations yet"
        # and "the LLM never failed" are different facts.
        "fallback_rate": round(fallback / decided, 4) if decided else None,
        "with_error": errors,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        # None, not 0.0, when the rates are unset -- see
        # `llm_orchestrator.estimate_cost_usd`. A dashboard showing $0.00 for
        # "we have not told it the price" would be read as "this is free".
        "cost_usd": round(cost_total, 6) if priced else None,
        "cost_per_conversation_usd": (
            round(cost_total / priced, 8) if priced else None),
        "priced_conversations": priced,
        "latency_p50_ms": _percentile(latencies, 0.50),
        "latency_p95_ms": _percentile(latencies, 0.95),
    }


def refund_totals(db: Session, since: Optional[datetime]) -> Dict[str, Any]:
    query = db.query(
        func.count(RefundTransaction.id),
        func.coalesce(func.sum(RefundTransaction.amount), 0),
    )
    if since is not None:
        query = query.filter(RefundTransaction.created_at >= since)
    count, total = query.one()
    return {"count": int(count or 0), "amount": str(total or "0.00")}


def complaint_volume(db: Session, since: Optional[datetime]) -> Dict[str, int]:
    query = db.query(Complaint.category, func.count(Complaint.id))
    if since is not None:
        query = query.filter(Complaint.created_at >= since)
    return {category: count for category, count in query.group_by(Complaint.category)}


def build(db: Session, window: Optional[str] = None) -> Dict[str, Any]:
    """Everything above, for one window.

    One call because these are read together: a latency change is only
    interesting next to the volume that produced it.
    """
    name, since = resolve_window(window)
    return {
        "window": name,
        "since": since,
        "generated_at": datetime.utcnow(),
        "models": latency_by_model(db, since),
        "confidence": confidence_histogram(db, since),
        "verdicts": verdict_mix(db, since),
        "llm": llm_routing_mix(db, since),
        "refunds": refund_totals(db, since),
        "complaints_by_category": complaint_volume(db, since),
    }
