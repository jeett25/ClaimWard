"""Request rate limiting.

Two endpoints need it for different reasons.

`/auth/login` is the obvious one, with a twist: password verification uses
Argon2id, which is *deliberately* slow. That makes an unthrottled login both a
credential-stuffing target and a cheap way to exhaust CPU -- a few hundred
concurrent attempts will starve the worker pool of the very threads that serve
real complaints. The limit protects availability as much as accounts.

The complaint chat is the other, and it is a spend vector: every turn can call
Groq. Without a cap, one script can burn the API budget, after which every
customer silently drops to the deterministic fallback.

**Storage is in-memory**, which is correct for one instance and wrong for
several: each worker would keep its own counter, so N workers mean N times the
limit. Moving to Redis is a one-line change to `storage_uri` once there is more
than one instance -- deliberately not done now, because an unnecessary Redis
dependency is its own availability risk.

Disabled under pytest: the suite logs in repeatedly from a single address and
would otherwise start failing on the limit rather than on anything real. See
FOODGUARD_RATELIMIT_ENABLED in tests/conftest.py.

⚠️ **Do not name that variable `RATELIMIT_ENABLED`.** slowapi reads a key of
exactly that name from the environment itself and uses the raw string, so
`RATELIMIT_ENABLED=false` sets `limiter.enabled` to the *string* `"false"` --
which is truthy, leaving limits on while appearing to switch them off. That
cost an hour here; the prefixed name avoids the collision entirely.
"""
from __future__ import annotations

import os

from slowapi import Limiter
from slowapi.util import get_remote_address

# Off only when explicitly disabled, so a missing variable in production cannot
# silently mean "no limits".
ENABLED = os.getenv("FOODGUARD_RATELIMIT_ENABLED", "true").strip().lower() not in {
    "0", "false", "no", "off",
}

# Writes an X-Forwarded-For-aware key only if a proxy is trusted to set it.
# get_remote_address reads request.client.host, which behind a reverse proxy is
# the proxy. That is a real limitation worth stating rather than papering over:
# until the hosting platform's forwarded headers are configured and trusted,
# all traffic through a single proxy shares one bucket. Revisit when hosting
# (Phase 5) -- trusting a client-settable header before then would let anyone
# bypass the limit by spoofing it.
limiter = Limiter(
    key_func=get_remote_address,
    enabled=ENABLED,
    default_limits=[],
    # Send X-RateLimit-* and, on a 429, Retry-After. Off by default in
    # slowapi, which leaves a throttled client with no idea when to try
    # again -- so it either hammers the endpoint or gives up. "delta-seconds"
    # rather than an HTTP date because it needs no clock agreement between
    # client and server.
    headers_enabled=True,
    retry_after="delta-seconds",
)

# Belt and braces against the collision described above: slowapi may have
# overwritten `enabled` from its own environment lookup with a string. Assign
# the real boolean back afterwards so the value is unambiguous.
limiter.enabled = ENABLED

# Named here rather than inline at the decorators, so the policy is reviewable
# in one place.
LOGIN_LIMIT = "5/minute"
CHAT_LIMIT = "20/minute"

# The public model playground. Lower than the others on purpose: it is the one
# unauthenticated endpoint that spends real inference time per request, so the
# limit is what stops a single address from occupying the models. Twelve a
# minute is generous for a person trying photographs by hand and useless to
# anyone scripting it.
DEMO_LIMIT = "12/minute"

# One-click entry to the demonstration portals. Higher than the password login
# because there is no credential to guess and no Argon2id verification to
# exhaust, but still bounded: it mints real sessions, and an unbounded session
# factory is worth nobody's trouble to leave open.
DEMO_LOGIN_LIMIT = "20/minute"
