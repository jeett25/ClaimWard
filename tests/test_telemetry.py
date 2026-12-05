"""Windowed aggregates over telemetry the system already records.

Two kinds of test here. The first set is pure-function: percentiles, window
resolution, bucketing. They are the parts with real edge cases -- an empty
series, a single sample, a confidence of exactly 1.0 -- and they need no
database.

The second set drives the endpoint, because three column names were wrong on
the first attempt (`ConversationMessage.llm_routing` does not exist,
`llm_routing` is JSON on the conversation, and `ComplaintDecision` timestamps
`decided_at` not `created_at`). Every one of those imports and parses fine and
fails only when a query runs, which is exactly what these cover.
"""
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.models.entities import ModelInferenceResult
from backend.services import telemetry_service as tel

client = TestClient(app)


# ── Percentiles ───────────────────────────────────────────────────────────

def test_percentile_of_an_empty_series_is_none_not_zero():
    """0.0 ms would plot as "instant"; absence of data is not a measurement."""
    assert tel._percentile([], 0.5) is None
    assert tel._percentile([], 0.95) is None


def test_percentile_of_a_single_sample_is_that_sample():
    assert tel._percentile([42.5], 0.5) == 42.5
    assert tel._percentile([42.5], 0.95) == 42.5


def test_percentiles_pick_plausible_ranks():
    values = [float(n) for n in range(1, 101)]      # 1..100
    assert tel._percentile(values, 0.50) == 50.0
    assert tel._percentile(values, 0.95) == 95.0


def test_the_top_percentile_never_runs_off_the_end():
    """Guards an off-by-one that would raise IndexError on small series."""
    for size in range(1, 12):
        values = [float(n) for n in range(size)]
        assert tel._percentile(values, 0.95) is not None
        assert tel._percentile(values, 1.0) == float(size - 1)


# ── Windows ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["24h", "7d", "30d", "all"])
def test_every_offered_window_resolves(name):
    resolved, since = tel.resolve_window(name)
    assert resolved == name
    assert (since is None) if name == "all" else isinstance(since, datetime)


@pytest.mark.parametrize("supplied", ["nonsense", "", None, "1h", "7D "])
def test_an_unknown_window_falls_back_rather_than_erroring(supplied):
    """A dashboard that 422s on a stale bookmark is worse than one that shows
    the default and names the window it used."""
    resolved, _ = tel.resolve_window(supplied)
    assert resolved in tel.WINDOWS
    if supplied == "7D ":
        assert resolved == "7d"        # whitespace and case are tolerated
    else:
        assert resolved == tel.DEFAULT_WINDOW


# ── The endpoint, against a real database ─────────────────────────────────

@pytest.fixture
def admin_headers():
    res = client.post("/api/auth/login", json={
        "email": "admin@foodguard.local", "password": "AdminSecurePass!2026"})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_telemetry_requires_an_admin():
    assert client.get("/api/admin/telemetry").status_code in (401, 403)


def test_telemetry_runs_every_query_against_the_real_schema(admin_headers, sample_complaint):
    """The point of this test is that it executes. Three column names were
    wrong on the first attempt and all three parsed cleanly."""
    res = client.get("/api/admin/telemetry", headers=admin_headers)
    assert res.status_code == 200, res.text
    body = res.json()
    for key in ("window", "generated_at", "models", "confidence",
                "verdicts", "llm", "refunds", "complaints_by_category"):
        assert key in body, f"missing {key}"


@pytest.mark.parametrize("window", ["24h", "7d", "30d", "all"])
def test_every_window_executes(admin_headers, sample_complaint, window):
    res = client.get(f"/api/admin/telemetry?window={window}", headers=admin_headers)
    assert res.status_code == 200, res.text
    assert res.json()["window"] == window


def test_an_unknown_window_is_answered_with_the_default(admin_headers, sample_complaint):
    res = client.get("/api/admin/telemetry?window=lastfortnight", headers=admin_headers)
    assert res.status_code == 200
    assert res.json()["window"] == tel.DEFAULT_WINDOW


def test_lifetime_metrics_are_untouched(admin_headers, sample_complaint):
    """`/metrics` and `/telemetry` are separate so a dashboard poll does not
    pay for both. This asserts the split did not disturb the cheap one."""
    res = client.get("/api/admin/metrics", headers=admin_headers)
    assert res.status_code == 200
    assert "total_complaints" in res.json()
    assert "models" not in res.json()


# ── Latency and the histogram, on rows this test writes ───────────────────

def test_failed_runs_are_counted_but_excluded_from_latency(db_session, sample_complaint):
    """A failed run records duration_ms 0.0 by convention. Averaging those in
    would make a broken model look like the fastest one in the system."""
    complaint_id = sample_complaint["id"]
    for status, duration in (("SUCCESS", 100.0), ("SUCCESS", 300.0), ("FAILED", 0.0)):
        db_session.add(ModelInferenceResult(
            complaint_id=complaint_id,
            model_name="latency_probe", model_version="test",
            status=status, duration_ms=Decimal(str(duration)),
            summary_verdict="X", confidence=Decimal("0.5000"),
        ))
    db_session.commit()

    rows = {r["model_name"]: r for r in tel.latency_by_model(db_session, None)}
    probe = rows["latency_probe"]
    assert probe["runs"] == 3
    assert probe["failures"] == 1
    assert probe["failure_rate"] == round(1 / 3, 4)
    # 0.0 must not be in the series
    assert probe["p50_ms"] >= 100.0
    assert probe["max_ms"] == 300.0


def test_a_confidence_of_exactly_one_lands_in_the_top_bucket(db_session, sample_complaint):
    """Without the clamp this would index an eleventh bucket and raise."""
    complaint_id = sample_complaint["id"]
    db_session.add(ModelInferenceResult(
        complaint_id=complaint_id,
        model_name="confidence_probe", model_version="test",
        status="SUCCESS", duration_ms=Decimal("10.0"),
        summary_verdict="X", confidence=Decimal("1.0000"),
    ))
    db_session.commit()

    histograms = {h["model_name"]: h for h in tel.confidence_histogram(db_session, None)}
    probe = histograms["confidence_probe"]
    assert len(probe["buckets"]) == 10
    assert probe["buckets"][-1]["count"] == 1
    assert sum(b["count"] for b in probe["buckets"]) == probe["total"]


def test_the_histogram_fractions_sum_to_one(db_session, sample_complaint):
    histograms = tel.confidence_histogram(db_session, None)
    for histogram in histograms:
        if histogram["total"]:
            total = sum(b["fraction"] for b in histogram["buckets"])
            assert abs(total - 1.0) < 0.01, f"{histogram['model_name']} sums to {total}"


def test_a_window_with_no_data_returns_empty_rather_than_failing(db_session):
    """An hour from now has no rows by definition."""
    future = datetime.utcnow() + timedelta(hours=1)
    assert tel.latency_by_model(db_session, future) == []
    assert tel.confidence_histogram(db_session, future) == []
    assert tel.refund_totals(db_session, future)["count"] == 0
    assert tel.llm_routing_mix(db_session, future)["fallback_rate"] is None


def test_fallback_rate_is_none_not_zero_when_nothing_was_routed(db_session):
    """"No conversations yet" and "the LLM never failed" are different facts,
    and a chart showing 0% for the first one is a lie."""
    future = datetime.utcnow() + timedelta(hours=1)
    mix = tel.llm_routing_mix(db_session, future)
    assert mix["decided"] == 0
    assert mix["fallback_rate"] is None
