"""Correlation, structured logging, and stage timing.

The problem this solves is narrow and worth stating exactly, because the
database already records more than most observability work would add.
`model_inference_results` carries `duration_ms`, `confidence`, `status` and
`error_message` for every model run, and `/admin/complaints/{id}/review`
already assembles a complaint's whole life in one read.

What was missing is the link in the other direction. There are twenty-odd
`logger.exception(...)` sites, and not one of them records *which complaint*
it was serving. In production that means a stack trace arrives with no way to
find the complaint it broke, while the database knows everything about that
complaint. Every call site stays as it is; the context comes from here.

## Why complaint_id and not just request_id

Most FastAPI logging guides correlate on the request. That is not enough here.
A complaint's life spans many requests over days -- intake, photo capture,
retakes, verification, decision, refund, appeal -- so the question a reader
actually has is "what happened to complaint X", not "what happened in request
Y". `complaint_id` is therefore the primary dimension and `request_id` the
secondary one.

## Why this is shaped like OpenTelemetry

`stage()` records a span name, attributes, a status and a duration, which is
deliberately the OTel span vocabulary. Adding an OTel exporter later is then a
change inside this module rather than a rewrite of its callers. No collector is
run today: at this scale the cost is real and the benefit over structured logs
is small.

## The one hard rule

Telemetry must never change behaviour. `stage()` lets the body's exception
propagate untouched -- the caller's error handling is unaffected -- but any
failure in the *recording* is swallowed. A bug in a log line must not fail a
refund.
"""
from __future__ import annotations

import contextvars
import logging
import re
import time
import uuid
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Tuple

# ── The correlation context ───────────────────────────────────────────────
#
# Plain ContextVars rather than structlog's own contextvar helpers, so that
# `get_complaint_id()` and the log lines can never disagree: there is one
# source of truth and the log processor reads it.

_request_id: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "foodguard_request_id", default=None
)
_complaint_id: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "foodguard_complaint_id", default=None
)

_VARS = {"request_id": _request_id, "complaint_id": _complaint_id}

# An inbound X-Request-ID is attacker-controlled and ends up in log lines, so
# it is accepted only in the shape we would have generated. Anything else is
# replaced rather than sanitised: a rejected id costs one broken trace, while a
# forged newline costs the integrity of the whole log stream.
_SAFE_ID = re.compile(r"\A[A-Za-z0-9_-]{8,64}\Z")

# Most complaint operations carry the id in the path, so the middleware can
# bind it without any endpoint knowing. Creation does not -- there is no id
# until the row exists -- which is why `bind_complaint` is also public and is
# called in the service layer.
COMPLAINT_PATH = re.compile(r"/complaints/([A-Za-z0-9-]{8,36})")


def new_request_id(incoming: Optional[str] = None) -> str:
    """Reuse a caller's request id when it is safe to, else mint one."""
    if incoming and _SAFE_ID.match(incoming):
        return incoming
    return uuid.uuid4().hex


def bind(**values: Optional[str]) -> List[Tuple[contextvars.ContextVar, Any]]:
    """Bind correlation values, returning tokens for `reset`."""
    tokens = []
    for name, value in values.items():
        var = _VARS.get(name)
        if var is not None:
            tokens.append((var, var.set(value)))
    return tokens


def reset(tokens: List[Tuple[contextvars.ContextVar, Any]]) -> None:
    for var, token in reversed(tokens):
        try:
            var.reset(token)
        except ValueError:
            # Set in a different context -- nothing to restore here. Not an
            # error worth surfacing: the context is about to be discarded.
            pass


def bind_complaint(complaint_id: Optional[str]) -> None:
    """Attach a complaint to everything logged from here on in this context.

    Deliberately fire-and-forget, with no token returned. Callers are request
    handlers and service functions whose context ends with the request, and
    making them manage a token would put a `finally` in the money path for no
    gain.
    """
    if complaint_id:
        _complaint_id.set(complaint_id)


def get_request_id() -> Optional[str]:
    return _request_id.get()


def request_id_of(request) -> Optional[str]:
    """The request's id, for code that may run after the context is reset.

    Prefers the ASGI scope, which survives `reset`; falls back to the
    contextvar for callers that have no request object to hand.
    """
    scoped = getattr(getattr(request, "state", None), "request_id", None)
    return scoped or _request_id.get()


def get_complaint_id() -> Optional[str]:
    return _complaint_id.get()


def current_context() -> Dict[str, str]:
    """The bound correlation values, omitting any that are unset."""
    return {k: v for k, v in
            (("request_id", _request_id.get()), ("complaint_id", _complaint_id.get()))
            if v}


# ── Structured logging ────────────────────────────────────────────────────

def _inject_correlation(logger, method_name, event_dict):
    """structlog processor: add the bound ids to every line.

    Applied to structlog's own loggers *and*, via `foreign_pre_chain`, to
    records from plain `logging.getLogger(__name__)` calls. That is what lets
    the existing call sites stay untouched.
    """
    event_dict.update(current_context())
    return event_dict


_configured = False


def configure_logging(*, json_logs: bool = True, level: str = "INFO") -> None:
    """Route stdlib logging through structlog. Idempotent.

    Called from `backend.main` at import. Not called at import of this module,
    because importing a module should not reconfigure the process's logging --
    that would reach into the test suite and any script that merely wants
    `bind_complaint`.
    """
    global _configured
    if _configured:
        return

    try:
        import structlog
    except ImportError:
        # The module's hard rule applies to its own dependencies: a missing
        # telemetry package costs telemetry, not the service. Plain logging
        # still works, and `_inject_correlation` is simply not applied -- so
        # lines lose their ids but nothing fails to start.
        logging.basicConfig(
            level=level.upper(),
            format="%(asctime)s %(levelname)s %(name)s %(message)s",
        )
        logging.getLogger(__name__).warning(
            "structlog is not installed; logs will not carry correlation ids"
        )
        _configured = True
        return

    shared = [
        _inject_correlation,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
    ]

    structlog.configure(
        processors=shared + [structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    renderer = (structlog.processors.JSONRenderer() if json_logs
                else structlog.dev.ConsoleRenderer(colors=True))

    formatter = structlog.stdlib.ProcessorFormatter(
        # foreign_pre_chain is the whole trick: it runs on records that did NOT
        # come from structlog, which is every existing logger.exception() in
        # this codebase.
        foreign_pre_chain=shared,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.format_exc_info,
            renderer,
        ],
    )

    handler = logging.StreamHandler()
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level.upper())

    # uvicorn installs its own handlers; let them bubble up to ours instead so
    # access and error lines carry the correlation ids too.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers.clear()
        lg.propagate = True

    _configured = True


def get_logger(name: str = "foodguard"):
    """A structlog logger, or a stdlib one if structlog is not installed.

    The fallback exists so that importing this module can never be the reason
    the app fails to start. A missing telemetry dependency should cost
    telemetry, not the service.
    """
    try:
        import structlog
        return structlog.get_logger(name)
    except ImportError:
        return logging.getLogger(name)


# ── Stage timing ──────────────────────────────────────────────────────────

@contextmanager
def stage(name: str, **attributes: Any) -> Iterator[Dict[str, Any]]:
    """Time one named step and log it once, with the bound correlation ids.

    Yields a dict the body may add to, for attributes only known once the work
    is done:

        with stage("decision_engine", category=category) as span:
            verdict = decide(...)
            span["verdict"] = verdict

    The body's exception always propagates -- this records the failure and
    re-raises, it never swallows. Only a failure in the recording itself is
    suppressed.
    """
    started = time.perf_counter()
    span: Dict[str, Any] = {}
    status = "ok"
    error_type: Optional[str] = None
    try:
        yield span
    except BaseException as exc:
        status = "error"
        error_type = type(exc).__name__
        raise
    finally:
        try:
            log = get_logger("foodguard.stage")
            # A failed stage logs at warning, not info: the whole point of the
            # field is to be filterable, and `level>=warning` is the filter
            # every log tool offers by default.
            emit = log.warning if status == "error" else log.info
            emit(
                "stage",
                span=name,
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                status=status,
                error_type=error_type,
                **{**attributes, **span},
            )
        except Exception:  # noqa: BLE001 - see the module docstring's hard rule
            pass


# ── Sentry ────────────────────────────────────────────────────────────────

# Values never worth sending off-site, whatever the frame they appear in.
_SCRUB_KEYS = frozenset({
    "password", "token", "secret", "authorization", "cookie", "api_key",
    "groq_api_key", "secret_key", "jwt", "session", "email", "phone",
    "address", "raw_detections", "file_bytes", "image", "picture",
})


def _scrub(event: Dict[str, Any], hint: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Drop request bodies and anything that looks like a secret or a person.

    The correlation ids are added instead, which is the point: an id is enough
    to find everything in our own database, so there is no reason to ship the
    complaint's contents to a third party.
    """
    try:
        request = event.get("request")
        if isinstance(request, dict):
            request.pop("data", None)
            request.pop("cookies", None)
            headers = request.get("headers")
            if isinstance(headers, dict):
                for key in list(headers):
                    if key.lower().replace("-", "_") in _SCRUB_KEYS:
                        headers[key] = "[scrubbed]"

        for frames_key in ("exception", "threads"):
            for entry in (event.get(frames_key) or {}).get("values") or []:
                for frame in (entry.get("stacktrace") or {}).get("frames") or []:
                    local_vars = frame.get("vars")
                    if isinstance(local_vars, dict):
                        for key in list(local_vars):
                            if key.lower() in _SCRUB_KEYS:
                                local_vars[key] = "[scrubbed]"

        event.setdefault("tags", {}).update(current_context())
    except Exception:  # noqa: BLE001 - never block an error report
        pass
    return event


def configure_sentry(dsn: Optional[str], *, environment: str,
                     release: Optional[str] = None) -> bool:
    """Initialise Sentry if a DSN is set. Returns whether it was enabled.

    Unset DSN means disabled, which is the right default: this is for the
    hosted deployment, and a developer running locally should not post their
    stack traces anywhere.
    """
    if not dsn:
        return False
    try:
        import sentry_sdk
    except ImportError:
        logging.getLogger(__name__).warning(
            "SENTRY_DSN is set but sentry-sdk is not installed; errors are not reported"
        )
        return False

    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        release=release,
        # PII off, and the scrubber on top of it. The ids in `tags` are how a
        # report is tied back to a complaint without carrying its contents.
        send_default_pii=False,
        # Error reporting only. Performance tracing is what an OTel exporter
        # would do, and doing both would pay twice for one picture.
        traces_sample_rate=0.0,
        before_send=_scrub,
    )
    return True


# ── ASGI middleware ───────────────────────────────────────────────────────

class CorrelationMiddleware:
    """Assign a request id, bind it, echo it back, and bind the complaint id.

    Written as pure ASGI rather than with `@app.middleware("http")` on
    purpose. That decorator uses Starlette's `BaseHTTPMiddleware`, which runs
    the rest of the app in a separate anyio task: the downstream task inherits
    a *copy* of the context, so anything the endpoint binds -- the complaint id
    in particular -- is invisible to the middleware and to anything else
    outside that copy. Pure ASGI middleware runs in the same task, so one
    `bind_complaint()` deep in the service layer is visible to every log line
    for the rest of the request.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        incoming = None
        for key, value in scope.get("headers") or []:
            if key == b"x-request-id":
                incoming = value.decode("latin-1", "replace")
                break

        request_id = new_request_id(incoming)
        tokens = bind(request_id=request_id, complaint_id=None)

        # Also on the ASGI scope, which is what `request.state` reads. The
        # contextvar is not enough on its own: an exception handler runs from
        # ServerErrorMiddleware, outside this middleware, and therefore *after*
        # the `reset` below -- measured returning None. The scope outlives the
        # context and is the only place the handler can still find the id.
        scope.setdefault("state", {})["request_id"] = request_id

        match = COMPLAINT_PATH.search(scope.get("path") or "")
        if match:
            bind_complaint(match.group(1))

        async def send_with_header(message):
            if message["type"] == "http.response.start":
                from starlette.datastructures import MutableHeaders
                MutableHeaders(scope=message)["x-request-id"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_header)
        except Exception:
            # Starlette's ServerErrorMiddleware is always the outermost layer,
            # so an unhandled exception is re-raised straight past this one and
            # the 500 it writes never reaches `send_with_header`. Measured
            # before this clause existed: an unhandled error in the money path
            # produced NO correlated log line anywhere -- the single failure a
            # reader most needs to trace was the one that left no trace.
            #
            # Logged here and re-raised untouched, so the app's error handling
            # and the response are exactly as they were.
            get_logger(__name__).exception(
                "unhandled_request_error",
                method=scope.get("method"),
                path=scope.get("path"),
            )
            raise
        finally:
            reset(tokens)
