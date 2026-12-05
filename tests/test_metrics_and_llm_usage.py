"""Step 3 (LLM usage) and step 4 (Prometheus counters).

The theme of both: a telemetry value must be absent rather than wrong. A cost
of $0.00 reported because nobody configured a price reads as "this is free",
and a p50 of 0 ms reads as "instant". Several tests here exist only to pin that
down.
"""
import pytest
from fastapi.testclient import TestClient

from backend.core import metrics as app_metrics
from backend.core.config import settings
from backend.main import app
from backend.services import llm_orchestrator as llm

client = TestClient(app)


# ── Cost estimation ───────────────────────────────────────────────────────

def test_cost_is_none_when_no_rate_is_configured(monkeypatch):
    """The default. A confidently wrong price is worse than an absent one --
    the published figures could not be confirmed against Groq's own page."""
    monkeypatch.setattr(settings, "GROQ_COST_PER_MTOK_IN", 0.0)
    monkeypatch.setattr(settings, "GROQ_COST_PER_MTOK_OUT", 0.0)
    assert llm.estimate_cost_usd(1000, 500) is None


def test_cost_uses_both_rates(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_COST_PER_MTOK_IN", 0.10)
    monkeypatch.setattr(settings, "GROQ_COST_PER_MTOK_OUT", 0.50)
    # 1000 in at $0.10/M = $0.0001; 500 out at $0.50/M = $0.00025
    assert llm.estimate_cost_usd(1000, 500) == pytest.approx(0.00035)


def test_cost_keeps_enough_decimals_to_be_nonzero(monkeypatch):
    """One routing call costs a fraction of a cent. Rounding to 4 places would
    report every single one as zero."""
    monkeypatch.setattr(settings, "GROQ_COST_PER_MTOK_IN", 0.10)
    monkeypatch.setattr(settings, "GROQ_COST_PER_MTOK_OUT", 0.50)
    assert llm.estimate_cost_usd(300, 80) > 0


def test_cost_tolerates_missing_token_counts(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_COST_PER_MTOK_IN", 0.10)
    monkeypatch.setattr(settings, "GROQ_COST_PER_MTOK_OUT", 0.50)
    assert llm.estimate_cost_usd(None, None) == 0.0


# ── Attaching usage ───────────────────────────────────────────────────────

def test_usage_is_copied_off_a_groq_response():
    routing = llm.Routing(category="SPILLAGE")
    llm._attach_usage(routing, {
        "usage": {"prompt_tokens": 412, "completion_tokens": 77, "total_tokens": 489},
    }, 843.21)
    assert routing.prompt_tokens == 412
    assert routing.completion_tokens == 77
    assert routing.total_tokens == 489
    assert routing.latency_ms == 843.21


def test_a_response_without_usage_does_not_raise():
    """Groq is third-party and the shape is not ours to guarantee. Losing a
    token count must not turn a successful routing into a fallback."""
    routing = llm.Routing(category="SPILLAGE")
    llm._attach_usage(routing, {}, 100.0)
    assert routing.total_tokens is None
    assert routing.latency_ms == 100.0


def test_a_malformed_usage_block_does_not_raise():
    routing = llm.Routing(category="SPILLAGE")
    llm._attach_usage(routing, {"usage": "not a dict"}, 100.0)
    assert routing.total_tokens is None


def test_the_fallback_path_carries_no_usage():
    """No call was made, so there is nothing to charge and no latency. Zeros
    here would make the fallback look like a free, instant LLM call."""
    routing = llm.fallback_routing("SPILLAGE", [], "no key")
    assert routing.source == "fallback"
    assert routing.total_tokens is None
    assert routing.cost_usd is None
    assert routing.latency_ms is None


# ── Route labels: the cardinality guard ───────────────────────────────────

@pytest.mark.parametrize("path,expected", [
    ("/api/admin/complaints/3f2b9c1a-8d44-4e71-9a02-1b7c5e6d0f93/review",
     "/api/admin/complaints/{id}/review"),
    ("/api/customer/orders/12345", "/api/customer/orders/{id}"),
    ("/api/complaints/CMP-20261205-0007", "/api/complaints/{id}"),
    ("/api/admin/complaints", "/api/admin/complaints"),
    ("/", "/"),
])
def test_id_shaped_segments_are_masked(path, expected):
    """A counter labelled with raw paths gains a series per complaint id, which
    is the standard way to take down a metrics backend."""
    assert app_metrics.route_label({"path": path}) == expected


def test_a_matched_route_uses_its_template():
    class _Route:
        path_format = "/api/admin/complaints/{complaint_id}"
    label = app_metrics.route_label(
        {"path": "/api/admin/complaints/abc", "route": _Route()})
    assert label == "/api/admin/complaints/{complaint_id}"


def test_recording_a_model_load_never_raises():
    app_metrics.record_model_load("spillage_detect", 1.25, ready=True)
    app_metrics.record_model_load("siamese", 9.5, ready=False)
    body = app_metrics.render().decode()
    assert "foodguard_model_load_seconds" in body
    assert "foodguard_models_ready" in body


# ── The endpoint ──────────────────────────────────────────────────────────

def test_metrics_is_disabled_until_a_token_is_set(monkeypatch):
    """Closed by default. An unset token must not mean "open to the internet",
    and 503 tells the operator what to do rather than implying bad credentials.
    """
    monkeypatch.setattr(settings, "METRICS_TOKEN", "")
    res = client.get("/metrics")
    assert res.status_code == 503
    assert "METRICS_TOKEN" in res.json()["detail"]


def test_metrics_is_never_served_openly(monkeypatch):
    """Whatever the configuration, there is no path that returns the body
    without a credential."""
    for token in ("", "   ", "a-real-token"):
        monkeypatch.setattr(settings, "METRICS_TOKEN", token)
        res = client.get("/metrics")
        assert res.status_code in (401, 503), f"open with METRICS_TOKEN={token!r}"
        assert "foodguard_http_requests_total" not in res.text


def test_a_correct_token_is_accepted(monkeypatch):
    monkeypatch.setattr(settings, "METRICS_TOKEN", "scrape-me-please")
    res = client.get("/metrics", headers={"Authorization": "Bearer scrape-me-please"})
    assert res.status_code == 200
    assert "foodguard_http_requests_total" in res.text


@pytest.mark.parametrize("header", [
    "Bearer wrong-token",
    "scrape-me-please",          # no Bearer prefix
    "Basic scrape-me-please",
    "",
])
def test_a_wrong_token_is_refused(monkeypatch, header):
    monkeypatch.setattr(settings, "METRICS_TOKEN", "scrape-me-please")
    res = client.get("/metrics", headers={"Authorization": header} if header else {})
    assert res.status_code == 401


def test_requests_are_counted_and_timed(monkeypatch):
    monkeypatch.setattr(settings, "METRICS_TOKEN", "scrape-me-please")
    headers = {"Authorization": "Bearer scrape-me-please"}
    client.get("/")
    body = client.get("/metrics", headers=headers).text
    assert 'foodguard_http_requests_total{method="GET",route="/",status="200"}' in body
    assert "foodguard_http_request_duration_seconds" in body


def test_a_rejected_login_shows_up_as_an_auth_failure(monkeypatch):
    monkeypatch.setattr(settings, "METRICS_TOKEN", "scrape-me-please")
    headers = {"Authorization": "Bearer scrape-me-please"}
    client.post("/api/auth/login",
                json={"email": "nobody@example.com", "password": "wrong-password"})
    body = client.get("/metrics", headers=headers).text
    assert "foodguard_auth_failures_total" in body


# ── The production posture guards ─────────────────────────────────────────
#
# These were added after noticing the validator checked COOKIE_SECURE and
# CORS_ORIGINS but not the two demo switches, either of which defaults to true.
# DEMO_LOGIN_ENABLED is an authentication bypass for four named accounts, one
# of them an admin; DEMO_REFRESH_ENABLED deletes data irrecoverably. The
# validator's own docstring is the argument for catching them here: "these are
# the mistakes that are invisible until they are exploited".

from pydantic import ValidationError

from backend.core.config import Settings

_PRODUCTION = {
    "ENVIRONMENT": "production",
    "COOKIE_SECURE": True,
    "CORS_ORIGINS": "https://claimward.example",
    "DATABASE_URL": "postgresql://localhost/foodguard",
    "SECRET_KEY": "a-genuinely-random-key-of-sufficient-length-1234567890",
    "DEMO_LOGIN_ENABLED": False,
    "DEMO_REFRESH_ENABLED": False,
}


def test_a_correctly_configured_production_deployment_boots():
    """The baseline, so the tests below fail for their own reason."""
    assert Settings(**_PRODUCTION).is_production


@pytest.mark.parametrize("field", ["DEMO_LOGIN_ENABLED", "DEMO_REFRESH_ENABLED"])
def test_a_demo_switch_left_on_refuses_to_boot_in_production(field):
    with pytest.raises(ValidationError) as caught:
        Settings(**{**_PRODUCTION, field: True})
    assert field in str(caught.value)


def test_the_secret_key_committed_to_docker_compose_is_blocklisted():
    """It was hardcoded in docker-compose.yml and committed, so it is public.
    It passed the length check and would have booted."""
    with pytest.raises(ValidationError):
        Settings(**{
            **_PRODUCTION,
            "SECRET_KEY": "foodguard-production-super-secret-key-32chars-minimum-length",
        })


def test_the_demo_switches_are_still_allowed_outside_production():
    """The demo is the point of the deployment a visitor sees; the guard must
    not make it impossible to run one."""
    settings_ = Settings(**{
        **_PRODUCTION,
        "ENVIRONMENT": "development",
        "COOKIE_SECURE": False,
        "CORS_ORIGINS": "http://localhost:3000",
        "DEMO_LOGIN_ENABLED": True,
        "DEMO_REFRESH_ENABLED": True,
    })
    assert settings_.DEMO_LOGIN_ENABLED is True


# ── ENVIRONMENT=demo: the hosted posture ──────────────────────────────────
#
# Added with the deploy work. The hosted deployment of this project is a
# portfolio demo: it is on the public internet over HTTPS, so every transport
# guarantee production makes must hold, but it must also let a visitor with no
# account into all four role portals. Under `production` it cannot boot; under
# `development` the COOKIE_SECURE and CORS checks are silently skipped and it
# would serve a session cookie over plain HTTP. Hence a third posture.

_DEMO = {
    **_PRODUCTION,
    "ENVIRONMENT": "demo",
    "DEMO_LOGIN_ENABLED": True,
    "DEMO_REFRESH_ENABLED": True,
}


def test_the_hosted_demo_posture_boots_with_the_demo_switches_on():
    settings_ = Settings(**_DEMO)
    assert settings_.is_demo
    assert settings_.is_hosted
    assert not settings_.is_production
    assert settings_.DEMO_LOGIN_ENABLED is True
    assert settings_.DEMO_REFRESH_ENABLED is True


@pytest.mark.parametrize("field", ["DEMO_LOGIN_ENABLED", "DEMO_REFRESH_ENABLED"])
def test_the_demo_switches_are_permitted_on_a_demo_deployment(field):
    """The inverse of the production test above, and the reason this posture
    exists at all."""
    assert Settings(**{**_DEMO, field: True}).is_demo


def test_an_insecure_cookie_still_refuses_to_boot_on_a_demo_deployment():
    """The whole point of naming the posture: `demo` drops ONLY the demo-switch
    guarantee. A demo that leaks its session is still leaking a session."""
    with pytest.raises(ValidationError) as caught:
        Settings(**{**_DEMO, "COOKIE_SECURE": False})
    assert "COOKIE_SECURE" in str(caught.value)


@pytest.mark.parametrize("origins", ["*", "http://claimward.example"])
def test_a_non_https_cors_origin_still_refuses_to_boot_on_a_demo_deployment(origins):
    with pytest.raises(ValidationError) as caught:
        Settings(**{**_DEMO, "CORS_ORIGINS": origins})
    assert "CORS_ORIGINS" in str(caught.value)


def test_development_remains_entirely_unchecked():
    """Guards against the posture split accidentally tightening local dev,
    which would break every contributor's .env."""
    settings_ = Settings(**{
        **_PRODUCTION,
        "ENVIRONMENT": "development",
        "COOKIE_SECURE": False,
        "CORS_ORIGINS": "http://localhost:3000,*",
        "DEMO_LOGIN_ENABLED": True,
    })
    assert not settings_.is_hosted
