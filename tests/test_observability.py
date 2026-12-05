"""Correlation, stage timing and the middleware.

These are regression tests for things that were measured to be broken while
building step 1, not hypotheticals:

* an unhandled 500 produced no correlated log line at all, because
  ServerErrorMiddleware re-raises past the middleware;
* the exception handler saw `request_id` as None, because the middleware's
  `reset` runs before the handler does;
* a client-supplied `X-Request-ID` went into log lines unvalidated.

Each of those has a test below. They are cheap and they guard the property the
whole phase rests on: that a log line can be tied back to a complaint.
"""
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from backend.core import observability as obs


# ── The inbound id is attacker-controlled ─────────────────────────────────

@pytest.mark.parametrize("supplied", [
    "bad\nid",                 # log injection: a forged second line
    "bad\rid",
    "x" * 65,                  # longer than we would ever mint
    "short",                   # shorter than 8
    "has spaces",
    "semi;colon",
    "",
    None,
])
def test_an_unsafe_request_id_is_replaced_not_sanitised(supplied):
    """Rejected wholesale, because a half-cleaned id is still attacker input.

    One broken trace is cheaper than a log stream whose line boundaries the
    caller controls.
    """
    minted = obs.new_request_id(supplied)
    assert minted != supplied
    assert obs._SAFE_ID.match(minted)


@pytest.mark.parametrize("supplied", ["client-supplied-1234", "a" * 64, "A_b-9" * 2])
def test_a_safe_request_id_is_reused_so_traces_join_up(supplied):
    assert obs.new_request_id(supplied) == supplied


# ── The context ───────────────────────────────────────────────────────────

def test_context_is_empty_until_something_is_bound():
    assert obs.current_context() == {}


def test_binding_and_resetting_round_trips():
    tokens = obs.bind(request_id="rid-12345678", complaint_id=None)
    try:
        obs.bind_complaint("cmp-abcdef12")
        assert obs.current_context() == {
            "request_id": "rid-12345678", "complaint_id": "cmp-abcdef12"}
    finally:
        obs.reset(tokens)
    assert obs.current_context() == {}


def test_unset_values_are_omitted_rather_than_sent_as_none():
    """A null in every log line is noise; absence is the signal."""
    tokens = obs.bind(request_id="rid-12345678")
    try:
        assert "complaint_id" not in obs.current_context()
    finally:
        obs.reset(tokens)


def test_the_processor_stamps_bound_ids_onto_a_plain_log_record():
    """This is why no existing `logger.exception` call site had to change."""
    # complaint_id is bound here too, so `reset` clears it. `bind_complaint`
    # returns no token by design, and it is the middleware's
    # `bind(complaint_id=None)` that bounds its lifetime in the real app.
    tokens = obs.bind(request_id="rid-12345678", complaint_id=None)
    try:
        obs.bind_complaint("cmp-abcdef12")
        event = obs._inject_correlation(None, "info", {"event": "detector finished"})
        assert event["request_id"] == "rid-12345678"
        assert event["complaint_id"] == "cmp-abcdef12"
        assert event["event"] == "detector finished"
    finally:
        obs.reset(tokens)


# ── stage() ───────────────────────────────────────────────────────────────

def test_stage_lets_the_bodys_exception_propagate_untouched():
    """Telemetry must never change behaviour. A swallowed error here would
    mean a failed verification silently reporting success."""
    sentinel = RuntimeError("engine died")
    with pytest.raises(RuntimeError) as caught:
        with obs.stage("decision_engine"):
            raise sentinel
    assert caught.value is sentinel


def test_stage_accepts_attributes_discovered_inside_the_body():
    with obs.stage("verification_pipeline", category="SPILLAGE") as span:
        span["models_run"] = 2
    assert span == {"models_run": 2}


def test_a_broken_log_call_inside_stage_does_not_fail_the_caller(monkeypatch):
    """The hard rule: a bug in a log line must not fail a refund."""
    def exploding_logger(name="foodguard"):
        raise ValueError("logging backend is down")

    monkeypatch.setattr(obs, "get_logger", exploding_logger)
    with obs.stage("verification_pipeline"):
        pass  # must simply return


def test_stage_still_reraises_when_logging_is_also_broken(monkeypatch):
    def exploding_logger(name="foodguard"):
        raise ValueError("logging backend is down")

    monkeypatch.setattr(obs, "get_logger", exploding_logger)
    with pytest.raises(KeyError):
        with obs.stage("decision_engine"):
            raise KeyError("real failure")


# ── The middleware ────────────────────────────────────────────────────────

@pytest.fixture
def correlated_app():
    app = FastAPI()

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        rid = obs.request_id_of(request)
        return JSONResponse(
            status_code=500,
            content={"detail": "server error", "request_id": rid},
            headers={"X-Request-ID": rid} if rid else None,
        )

    app.add_middleware(obs.CorrelationMiddleware)

    @app.get("/probe")
    def probe():
        return {"request_id": obs.get_request_id(),
                "complaint_id": obs.get_complaint_id()}

    @app.get("/complaints/{complaint_id}/review")
    def review(complaint_id: str):
        return {"complaint_id": obs.get_complaint_id()}

    @app.get("/deep")
    def deep():
        obs.bind_complaint("bound-in-service-layer")
        return {"complaint_id": obs.get_complaint_id()}

    @app.get("/complaints/{complaint_id}/boom")
    def boom(complaint_id: str):
        raise RuntimeError("unhandled in the money path")

    return TestClient(app, raise_server_exceptions=False)


def test_every_response_echoes_the_request_id(correlated_app):
    response = correlated_app.get("/probe")
    assert response.headers["x-request-id"] == response.json()["request_id"]
    assert response.json()["request_id"]


def test_the_complaint_id_is_bound_from_the_url_without_the_endpoint_knowing(correlated_app):
    """Most complaint operations carry the id in the path, so no handler needs
    to remember to bind it."""
    response = correlated_app.get("/complaints/abc12345-def6-7890/review")
    assert response.json()["complaint_id"] == "abc12345-def6-7890"


def test_a_complaint_bound_deep_in_the_service_layer_is_visible(correlated_app):
    """Why this is pure ASGI and not BaseHTTPMiddleware: the latter runs the
    app in a separate task with a COPY of the context, so a bind inside a
    service would be invisible."""
    assert correlated_app.get("/deep").json()["complaint_id"] == "bound-in-service-layer"


def test_a_request_without_a_complaint_does_not_inherit_a_previous_one(correlated_app):
    correlated_app.get("/complaints/abc12345-def6-7890/review")
    assert correlated_app.get("/probe").json()["complaint_id"] is None


def test_an_unhandled_error_still_returns_the_request_id(correlated_app):
    """Measured broken: the handler runs after the middleware's reset, so it
    reads the id off the ASGI scope rather than the contextvar."""
    response = correlated_app.get("/complaints/cmp-abc12345/boom")
    assert response.status_code == 500
    assert response.json()["request_id"]
    assert response.headers["x-request-id"] == response.json()["request_id"]


def test_an_unhandled_error_is_logged_while_the_correlation_is_still_bound(
        correlated_app, monkeypatch):
    """Measured broken: ServerErrorMiddleware re-raises past the middleware,
    so without an explicit except clause an unhandled 500 produced no
    correlated line anywhere.

    The assertion is on the context *at the moment of the call*, which is the
    property that matters: logging after `reset` would record the event with no
    ids and be useless.
    """
    captured = []

    class _Recorder:
        def exception(self, event, **kw):
            captured.append((event, kw, obs.current_context()))

        def __getattr__(self, _name):
            return lambda *a, **k: None

    monkeypatch.setattr(obs, "get_logger", lambda name="foodguard": _Recorder())

    correlated_app.get("/complaints/cmp-abc12345/boom")

    assert captured, "an unhandled 500 must leave a log line"
    event, kwargs, context = captured[0]
    assert event == "unhandled_request_error"
    assert kwargs["path"] == "/complaints/cmp-abc12345/boom"
    assert kwargs["method"] == "GET"
    assert context["complaint_id"] == "cmp-abc12345"
    assert context["request_id"]


def test_the_context_does_not_leak_between_requests(correlated_app):
    correlated_app.get("/probe")
    assert obs.get_request_id() is None
    assert obs.get_complaint_id() is None


def test_a_non_http_scope_passes_straight_through():
    """Lifespan and websocket scopes have no headers to read."""
    seen = []

    async def downstream(scope, receive, send):
        seen.append(scope["type"])

    mw = obs.CorrelationMiddleware(downstream)

    import asyncio
    asyncio.run(mw({"type": "lifespan"}, None, None))
    assert seen == ["lifespan"]
