#!/bin/sh
# Backend container entrypoint.
#
# The ORDER of the two database steps below is not cosmetic, and getting it
# wrong breaks a fresh deployment in a way that is hard to read:
#
#   scripts/seed_data.py calls Base.metadata.create_all(). On an empty
#   database that builds the whole schema WITHOUT writing alembic_version --
#   so the subsequent `alembic upgrade head` tries to CREATE TABLE on tables
#   that already exist and dies. Alembic must go first; create_all() then
#   finds every table present and does nothing.
#
# Both steps are idempotent, so this is safe on every restart:
#   - `alembic upgrade head` is a no-op once at head.
#   - seed_data.py looks for admin@foodguard.local and skips if present.
set -e

echo "[entrypoint] waiting for the database..."
# Postgres accepts TCP connections slightly before it will accept queries, and
# compose's depends_on healthcheck does not cover a managed database at all.
# Retry rather than crash-loop: a container that dies on a two-second race
# looks identical to a container with a wrong password.
#
# The probe imports the application's OWN engine rather than calling
# create_engine() on settings.DATABASE_URL itself. That distinction is not
# cosmetic: SQLAlchemy 2.1 resolves a bare `postgresql://` URL to psycopg
# (v3), which this project does not install -- it pins psycopg2-binary. So a
# hand-rolled create_engine() here dies with "No module named 'psycopg'"
# while the application next to it connects perfectly.
# backend/database/session.py already rewrites the URL to whichever driver is
# importable, and importing from it keeps that logic in one place.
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
        echo "[entrypoint] database unreachable after 30 attempts; giving up." >&2
        # Run it once more without swallowing stderr, so the log says WHY.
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

# Seeding is opt-in. A deployment holding anything real must not have a seed
# script run against it on boot, so this does nothing unless asked.
if [ "${SEED_ON_START:-false}" = "true" ]; then
    echo "[entrypoint] seeding demonstration data (skips if already seeded)..."
    python scripts/seed_data.py --deterministic
fi

echo "[entrypoint] starting uvicorn..."
# --workers 1, deliberately. Two separate reasons converge on it:
#   * the in-process 24-hour demo scheduler would run once per worker;
#   * prometheus-client counters are per-process, so a scrape appears to jump
#     backwards as the load balancer moves between workers.
# Concurrency comes from async handlers and the threadpool, not processes.
#
# --proxy-headers plus --forwarded-allow-ips is what makes the rate limiter
# work at all behind Caddy. slowapi keys on request.client.host; without these
# that is the PROXY's address for every request, so all visitors would share
# one 12/minute bucket on the public demo endpoint and lock each other out.
# "*" is safe here because the only thing that can reach this port is Caddy on
# the same Docker network -- the port is never published to the host.
exec uvicorn backend.main:app \
    --host 0.0.0.0 \
    --port "${PORT:-8000}" \
    --workers 1 \
    --proxy-headers \
    --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-*}" \
    --timeout-keep-alive 65
