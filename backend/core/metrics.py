"""Prometheus counters for the operational surface.

Everything here is recorded in **one** place: a middleware that already sees
every request and its status. That is deliberate. The alternative was editing
`auth.py` for failed logins, the rate-limit handler for rejections and
`demo.py` for playground usage -- three call sites to keep in step, each easy
to forget when a fourth appears. One middleware gets all of them, and a new
endpoint is counted the day it is added without anyone remembering to.

What it does *not* cover is business aggregates. Latency per model, confidence
distributions, verdict mix and refund totals live in `/admin/telemetry`, behind
the admin role, because refund figures are not infrastructure telemetry. This
module stays technical.

## Path templates, not paths

The label is the matched route template -- `/api/admin/complaints/{complaint_id}`
-- never the request path. A counter labelled with the raw path gains a new
series per complaint id, which is the standard way to make a metrics backend
fall over. Where the template cannot be recovered, the path is normalised by
replacing anything id-shaped.

## One caveat, for the hosted deployment

With more than one worker process each keeps its own counters, so a scrape hits
whichever worker answers and the numbers look like they jump backwards. The fix
is `PROMETHEUS_MULTIPROC_DIR`, which needs a writable volume shared by the
workers. Single-worker deployments are unaffected. This is the same shape of
problem as the in-process demo scheduler already documented in ROADMAP Phase 5.
"""
from __future__ import annotations

import re
import time
from typing import Optional

try:
    from prometheus_client import (
        CONTENT_TYPE_LATEST,
        CollectorRegistry,
        Counter,
        Gauge,
        Histogram,
        generate_latest,
    )
    AVAILABLE = True
except ImportError:  # pragma: no cover - degrades, same rule as observability
    AVAILABLE = False
    CONTENT_TYPE_LATEST = "text/plain; charset=utf-8"


# A private registry rather than the global default. The default collects
# process and GC stats from whatever else imports prometheus_client, and a
# metrics endpoint should export what this application chose to export.
REGISTRY = CollectorRegistry() if AVAILABLE else None

if AVAILABLE:
    REQUESTS = Counter(
        "foodguard_http_requests_total",
        "HTTP requests by route template, method and status class.",
        ["method", "route", "status"],
        registry=REGISTRY,
    )
    # Buckets chosen for this application, not the library default. A complaint
    # runs YOLO and sometimes DINOv2 on CPU, so the interesting range is
    # hundreds of milliseconds to several seconds -- the default buckets top out
    # at 10s but crowd everything useful below 0.5.
    LATENCY = Histogram(
        "foodguard_http_request_duration_seconds",
        "Wall-clock duration of an HTTP request.",
        ["method", "route"],
        buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
        registry=REGISTRY,
    )
    AUTH_FAILURES = Counter(
        "foodguard_auth_failures_total",
        "Rejected authentication attempts, by route.",
        ["route"],
        registry=REGISTRY,
    )
    RATE_LIMITED = Counter(
        "foodguard_rate_limited_total",
        "Requests refused by the rate limiter, by route.",
        ["route"],
        registry=REGISTRY,
    )
    UNHANDLED = Counter(
        "foodguard_unhandled_errors_total",
        "Requests that ended in an unhandled exception, by route.",
        ["route"],
        registry=REGISTRY,
    )
    MODEL_LOAD_SECONDS = Gauge(
        "foodguard_model_load_seconds",
        "Time taken to load a model into memory at startup.",
        ["model"],
        registry=REGISTRY,
    )
    MODELS_READY = Gauge(
        "foodguard_models_ready",
        "1 when a model is loaded and able to serve, 0 otherwise.",
        ["model"],
        registry=REGISTRY,
    )


# Segments that are identifiers rather than route structure: UUIDs, hex ids,
# plain integers, and the project's own CMP-/ORD- style references.
_ID_LIKE = re.compile(
    r"\A([0-9a-fA-F]{8}-[0-9a-fA-F-]{4,}|[0-9a-fA-F]{16,}|\d+|[A-Z]{2,4}-[A-Z0-9-]{4,})\Z"
)


def route_label(scope) -> str:
    """The matched route template, else the path with ids masked.

    `scope["route"]` is set by Starlette's router once a request has matched,
    which is before the response starts -- so by the time this is read on the
    way out, the template is available for every routed request. A 404 never
    matches, and masking keeps it to a single series.
    """
    route = scope.get("route")
    path_format = getattr(route, "path_format", None) or getattr(route, "path", None)
    if path_format:
        return path_format
    raw = scope.get("path") or "/"
    masked = "/".join(
        "{id}" if _ID_LIKE.match(segment) else segment
        for segment in raw.split("/")
    )
    return masked or "/"


def record_model_load(model: str, seconds: float, ready: bool = True) -> None:
    """Startup cost of one model. Never raises.

    Worth a metric of its own because `ML_RETRAINING_NOTES` 5.4 records that the
    first DINOv2 download can take long enough to expire a capture token, which
    fails an honest customer's complaint for a reason they cannot see.
    """
    if not AVAILABLE:
        return
    try:
        MODEL_LOAD_SECONDS.labels(model=model).set(round(seconds, 3))
        MODELS_READY.labels(model=model).set(1 if ready else 0)
    except Exception:  # noqa: BLE001 - telemetry never fails the caller
        pass


def render() -> bytes:
    """The exposition text, or an empty body if the library is absent."""
    if not AVAILABLE:
        return b""
    return generate_latest(REGISTRY)


class MetricsMiddleware:
    """Count and time every request.

    Separate from `CorrelationMiddleware` rather than folded into it: one binds
    context and one counts, and a failure in counting should not be able to
    break correlation. Both are pure ASGI and both are cheap.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if not AVAILABLE or scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET")
        started = time.perf_counter()
        status_holder = {"code": 500}

        async def send_counting(message):
            if message["type"] == "http.response.start":
                status_holder["code"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_counting)
        except Exception:
            try:
                UNHANDLED.labels(route=route_label(scope)).inc()
            except Exception:  # noqa: BLE001
                pass
            raise
        finally:
            try:
                route = route_label(scope)
                status = status_holder["code"]
                REQUESTS.labels(
                    method=method, route=route, status=str(status)
                ).inc()
                LATENCY.labels(method=method, route=route).observe(
                    time.perf_counter() - started
                )
                # 401/403 on any route is a rejected credential; counting it
                # here rather than in auth.py means a new protected endpoint is
                # covered the day it is added.
                if status in (401, 403):
                    AUTH_FAILURES.labels(route=route).inc()
                elif status == 429:
                    RATE_LIMITED.labels(route=route).inc()
            except Exception:  # noqa: BLE001 - never fail a request to count it
                pass
