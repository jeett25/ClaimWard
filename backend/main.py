import secrets

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from backend.core.config import settings
from backend.core import metrics as app_metrics
from backend.core import observability
from backend.core.ratelimit import limiter
from backend.core import demo_scheduler
from backend.api.auth import router as auth_router
from backend.api.customer import router as customer_router
from backend.api.chat import router as chat_router
from backend.api.restaurant import router as restaurant_router
from backend.api.delivery import router as delivery_router
from backend.api.admin import router as admin_router
from backend.api.appeals import router as appeals_router
from backend.api.storage_router import router as storage_router
from backend.api.models_health import router as health_router
from backend.api.demo import router as demo_router

# Logging and error reporting come first, before the app object exists: model
# loading and router import both log, and a line emitted before configuration
# would miss the JSON renderer and the correlation processor entirely.
observability.configure_logging(json_logs=settings.LOG_JSON, level=settings.LOG_LEVEL)
_sentry_on = observability.configure_sentry(
    settings.SENTRY_DSN or None,
    environment=settings.ENVIRONMENT,
    release=f"{settings.PROJECT_NAME}@1.0.0",
)
observability.get_logger(__name__).info(
    "startup", environment=settings.ENVIRONMENT, sentry=_sentry_on,
    log_json=settings.LOG_JSON,
)

# The schema is Alembic's, not the app's.
#
# This module used to call Base.metadata.create_all() at import time. That is
# fine until migrations exist, and actively harmful afterwards: tables created
# outside migration control leave alembic_version claiming a revision the
# database does not actually match, and the next migration then fails or, worse,
# half-applies. Run `alembic upgrade head` before starting the app -- the
# Dockerfile's CMD does exactly that.

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Food Delivery & AI Complaint Verification Platform API",
    version="1.0.0",
    docs_url=f"{settings.API_V1_STR}/docs",
    openapi_url=f"{settings.API_V1_STR}/openapi.json"
)

# Rate limiting. slowapi reads the limiter off app.state, and without the
# exception handler a tripped limit surfaces as an unhandled 500 rather than
# the 429 the client should see.
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Return a correlated 500 instead of an opaque one.

    This exists for the header. `CorrelationMiddleware` logs the failure, but
    it cannot put the id on the response: ServerErrorMiddleware writes that
    response from outside the middleware stack. A handler registered here runs
    in the same context, so it can read the id and hand it to the caller --
    which is what makes "I got an error, here is my id" a usable support path.

    The body deliberately says nothing about what failed. The id is the whole
    payload; everything else is in our own logs.
    """
    request_id = observability.request_id_of(request)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": "Something went wrong on our side. Quote the request id if you report it.",
            "request_id": request_id,
        },
        headers={"X-Request-ID": request_id} if request_id else None,
    )


# CORS setup.
#
# Note the browser does not normally reach this: the Next.js frontend calls
# a same-origin /api path and rewrites it to the backend server-side (see
# frontend/next.config.js), so no preflight occurs. This matters for direct
# API consumers and /api/docs -- and it has to come from the environment,
# because a hosted frontend's origin is not knowable at build time.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Counting goes on before correlation, so correlation ends up outermost and
# every request -- including one the counter chokes on -- still gets an id.
app.add_middleware(app_metrics.MetricsMiddleware)

# Correlation. Added last of the middlewares, which in Starlette makes it the
# OUTERMOST: a request rejected by CORS, or one that fails before routing, still
# gets an id and still logs under it. Added before CORS it would see neither.
app.add_middleware(observability.CorrelationMiddleware)

# The 24-hour demonstration refresh, if this deployment wants it.
demo_scheduler.start(app)

# Mount API Routers
app.include_router(auth_router, prefix=settings.API_V1_STR)
app.include_router(customer_router, prefix=settings.API_V1_STR)
app.include_router(chat_router, prefix=settings.API_V1_STR)
app.include_router(restaurant_router, prefix=settings.API_V1_STR)
app.include_router(delivery_router, prefix=settings.API_V1_STR)
app.include_router(admin_router, prefix=settings.API_V1_STR)
app.include_router(appeals_router, prefix=settings.API_V1_STR)
app.include_router(storage_router, prefix=settings.API_V1_STR)
app.include_router(health_router, prefix=settings.API_V1_STR)
# Public, unauthenticated, rate limited. See the module docstring.
app.include_router(demo_router, prefix=settings.API_V1_STR)

@app.on_event("startup")
def _warm_models() -> None:
    """Pay the model-loading cost here rather than inside a complaint."""
    if not settings.WARM_MODELS_AT_STARTUP:
        observability.get_logger(__name__).info(
            "model_warmup_skipped", reason="WARM_MODELS_AT_STARTUP is false")
        return
    from backend.ai_adapters.model_registry import ModelRegistry
    timings = ModelRegistry.get_instance().warm()
    observability.get_logger(__name__).info("model_warmup_complete", timings=timings)


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics(request: Request):
    """Prometheus exposition. Technical counters only.

    Gated by a bearer token, and **disabled until one is set**. A session
    cookie is not an option here: the consumer is a scraper, which cannot log
    in, so reusing `require_roles` would have gated the endpoint against the
    only client it has. Closed-by-default is the other half -- route names and
    request volumes are infrastructure detail, and an unset token must not mean
    "open to the internet".

    Business aggregates are deliberately NOT here. Latency per model,
    confidence distributions and refund totals are at /admin/telemetry, behind
    the admin role, because refund figures are not infrastructure telemetry.
    """
    expected = settings.METRICS_TOKEN.strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Metrics are disabled. Set METRICS_TOKEN to enable scraping.",
        )

    supplied = (request.headers.get("authorization") or "").strip()
    # compare_digest rather than ==: a check that returns on the first wrong
    # byte leaks the token's prefix to anyone who can time the response.
    if not (supplied.startswith("Bearer ")
            and secrets.compare_digest(supplied[7:], expected)):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Provide the metrics bearer token.",
        )

    if not app_metrics.AVAILABLE:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="prometheus-client is not installed.",
        )
    return Response(content=app_metrics.render(),
                    media_type=app_metrics.CONTENT_TYPE_LATEST)


@app.get("/")
def root():
    return {
        "app": settings.PROJECT_NAME,
        "docs": f"{settings.API_V1_STR}/docs",
        "status": "online"
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host="0.0.0.0", port=8000, reload=True)
