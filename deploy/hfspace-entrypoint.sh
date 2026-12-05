#!/bin/sh
# Entrypoint for the single-container Hugging Face Space.
#
# Two processes, one container, one exposed port:
#
#   node server.js   on $PORT (7860)  -- what the Space exposes
#        └─ /api/*  -> uvicorn on 127.0.0.1:$BACKEND_PORT (8000)
#
# The shell is the supervisor. That is adequate here precisely because the
# two processes are not independent: if the API dies the site is useless, so
# the correct response is to exit and let the Space restart the whole thing,
# not to keep serving a frontend with no backend.
set -e

BACKEND_PORT="${BACKEND_PORT:-8000}"
PORT="${PORT:-7860}"

# ── Database ──────────────────────────────────────────────────────
# Order matters and is load-bearing: scripts/seed_data.py calls
# Base.metadata.create_all(), which on an empty database builds the schema
# WITHOUT writing alembic_version -- so a later `alembic upgrade head` tries
# to create tables that already exist and fails. Alembic first, always.
#
# The probe imports the application's own engine rather than calling
# create_engine() on the URL: SQLAlchemy 2.1 resolves a bare postgresql://
# to psycopg v3, which this project does not install.
echo "[entrypoint] waiting for the database..."
ATTEMPTS=0
until python -c "
import sys
from sqlalchemy import text
from backend.database.session import engine
try:
    with engine.connect() as conn:
        conn.execute(text('select 1'))
except Exception as exc:
    print(exc, file=sys.stderr); sys.exit(1)
" 2>/dev/null; do
    ATTEMPTS=$((ATTEMPTS + 1))
    if [ "$ATTEMPTS" -ge 30 ]; then
        echo "[entrypoint] database unreachable after 30 attempts." >&2
        python -c "
from sqlalchemy import text
from backend.database.session import engine
with engine.connect() as conn:
    conn.execute(text('select 1'))
"
        exit 1
    fi
    sleep 2
done
echo "[entrypoint] database is up."

echo "[entrypoint] applying migrations..."
alembic upgrade head

# Unconditional, and deliberately NOT part of seeding.
#
# This is the one piece of state whose lifetime differs here: Postgres is
# managed and persistent, the container filesystem is wiped on every restart.
# seed_data.py skips itself once the admin row exists, so from the second
# boot onward nothing would ever put the menu photographs back and every one
# of them would 404 -- while the logs happily reported a successful start.
echo "[entrypoint] restoring menu photographs..."
python scripts/restore_menu_media.py

if [ "${SEED_ON_START:-true}" = "true" ]; then
    echo "[entrypoint] seeding (skips if already seeded)..."
    python scripts/seed_data.py --deterministic
fi

# ── Backend ───────────────────────────────────────────────────────
# One worker: the in-process 24-hour demo scheduler would otherwise run once
# per worker, and prometheus-client counters are per-process.
#
# No --proxy-headers here, unlike the compose deployment. Every request
# arrives from Next on the loopback interface, so the peer address is always
# 127.0.0.1 and trusting a forwarded header would let any client spoof its
# own rate-limit bucket. Rate limiting is therefore shared across visitors on
# this deployment -- a real limitation, and the honest trade for one origin.
echo "[entrypoint] starting backend on 127.0.0.1:${BACKEND_PORT}..."
uvicorn backend.main:app \
    --host 127.0.0.1 \
    --port "${BACKEND_PORT}" \
    --workers 1 \
    --timeout-keep-alive 65 &
BACKEND_PID=$!

# If the backend exits, take the container with it rather than serving a
# frontend whose every API call fails.
trap 'echo "[entrypoint] shutting down"; kill -TERM "$BACKEND_PID" 2>/dev/null; exit 0' TERM INT

echo "[entrypoint] waiting for the models to warm..."
WAITED=0
until curl -fsS "http://127.0.0.1:${BACKEND_PORT}/api/system/health" >/dev/null 2>&1; do
    if ! kill -0 "$BACKEND_PID" 2>/dev/null; then
        echo "[entrypoint] backend died during startup." >&2
        wait "$BACKEND_PID"
        exit 1
    fi
    WAITED=$((WAITED + 2))
    if [ "$WAITED" -ge 300 ]; then
        echo "[entrypoint] backend did not become healthy within 300s." >&2
        exit 1
    fi
    sleep 2
done
echo "[entrypoint] backend healthy after ~${WAITED}s."

# ── Frontend ──────────────────────────────────────────────────────
# Foreground, so the container's lifetime is the site's lifetime.
echo "[entrypoint] starting frontend on 0.0.0.0:${PORT}..."
cd /app/frontend
exec node server.js
