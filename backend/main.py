from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from backend.core.config import settings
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
