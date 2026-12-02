"""The Groq circuit breaker.

A *failed* Groq call was already handled correctly: it raises and
fallback_routing() takes over. The gap was a *slow* one. _request runs
synchronously inside the request handler, so a reachable but unresponsive Groq
blocks a worker thread for the whole timeout on every complaint -- and FastAPI's
threadpool is bounded, so enough concurrent complaints stall logins and admin
screens too, not just the chat.

These tests assert the breaker stops paying that timeout once the outage is
established.
"""
import httpx
import pytest

from backend.services import llm_orchestrator as orch


@pytest.fixture(autouse=True)
def clean_breaker(monkeypatch):
    """A key must be present or is_available() short-circuits on that instead."""
    monkeypatch.setattr(orch.settings, "GROQ_API_KEY", "test-key-not-used")
    orch.reset_circuit()
    yield
    orch.reset_circuit()


def _route():
    return orch.route_complaint(
        order_summary="1x Gulab Jamun",
        allowed_ingredients=["gulabjamun"],
        selected_category=None,
        selected_item=None,
        description="some are missing",
    )


def test_a_timing_out_groq_opens_the_breaker(monkeypatch):
    """Three timeouts, then no further calls are attempted."""
    calls = {"n": 0}

    def slow(*args, **kwargs):
        calls["n"] += 1
        raise httpx.ReadTimeout("simulated slow Groq")

    monkeypatch.setattr(orch, "_request", slow)

    # Each of the first three complaints pays the timeout and falls back.
    for _ in range(orch.CB_FAILURE_THRESHOLD):
        assert _route().source == "fallback"

    assert orch.circuit_state()["open"] is True
    attempts_before = calls["n"]

    # The fourth must not touch the network at all.
    assert _route().source == "fallback"
    assert calls["n"] == attempts_before, (
        "breaker is open, so no further Groq call should have been attempted"
    )


def test_a_success_closes_the_breaker(monkeypatch):
    """One good call clears the failure count."""
    def fail(*args, **kwargs):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(orch, "_request", fail)
    _route()
    _route()
    assert orch.circuit_state()["consecutive_failures"] == 2
    assert orch.circuit_state()["open"] is False  # threshold not yet reached

    def ok(*args, **kwargs):
        return {"choices": [{"message": {"content": '{"category": "QUANTITY_SHORTAGE"}'}}]}

    monkeypatch.setattr(orch, "_request", ok)
    _route()
    assert orch.circuit_state()["consecutive_failures"] == 0
    assert orch.circuit_state()["open"] is False


def test_the_breaker_reopens_for_a_trial_after_the_window(monkeypatch):
    """It half-opens once the window elapses, rather than staying open forever."""
    def fail(*args, **kwargs):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(orch, "_request", fail)
    for _ in range(orch.CB_FAILURE_THRESHOLD):
        _route()
    assert orch.circuit_state()["open"] is True

    # Wind the clock past the window instead of sleeping for it.
    base = orch.time.monotonic()
    monkeypatch.setattr(orch.time, "monotonic", lambda: base + orch.CB_OPEN_SECONDS + 1)

    assert orch.is_available() is True, "should half-open for a trial call"


def test_an_absent_api_key_still_short_circuits(monkeypatch):
    """The no-key path must keep working, breaker or not."""
    monkeypatch.setattr(orch.settings, "GROQ_API_KEY", "")
    assert orch.is_available() is False
