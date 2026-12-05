# Phase 5a — Observability plan

Written 2026-12-05, before any code. The scope here is deliberately smaller
than "add observability", because an audit of what already exists found the
per-complaint layer largely built.

---

## 1. The decision on tooling: no LLM framework

**Not LangChain.** The entire LLM surface is `backend/services/llm_orchestrator.py`
— 412 lines calling Groq over raw `httpx`. It already has a circuit breaker
(`_circuit_is_open` / `_record_failure` / `circuit_state`), strict-JSON schema
requests, code-side re-validation of everything returned, a money-promise
regex filter, and deterministic fallback routing when the key is missing or the
limit is hit.

Adopting LangChain would mean rewriting that to get less. Its value is
orchestrating chains and agents; there is one call here, which classifies a
complaint. The documented safety property — *"by architecture rather than by
prompting: none of those code paths read anything this module returns"* — is a
hand-written guarantee, and a framework would obscure the very thing that makes
it auditable. It would also add a large dependency tree to an image already
carrying torch, ultralytics and both OpenCV builds.

**Not LangSmith either.** It is built for LLM chains. This system is four vision
models and a deterministic rule engine, with one LLM call at intake. LangSmith
has no concept of *"the foreign-object detector returned 0.31 and the verdict
ladder fell through to MANUAL_REVIEW"*, which is the thing that needs to be
visible. It would also mean sending complaint text to a third party.

**Chosen: self-contained, plus Sentry for errors.** The stage instrumentation is
written in an OpenTelemetry-compatible shape — span name, attributes, status,
duration — behind a thin internal interface, so adding an OTel exporter later is
a config change rather than a rewrite. That keeps the option (and the resume
keyword) without paying for a collector now.

| dependency | why | size |
|---|---|---|
| `structlog` | JSON logs with contextvar binding | tiny, pure Python |
| `sentry-sdk` | unhandled errors once hosted | ~1 MB |
| `prometheus-client` | `/metrics` text endpoint | tiny |

Three small dependencies. No external collector, no added hosting cost.

---

## 2. What already exists — do not rebuild it

This was audited before planning, and it changes the scope materially.

`/admin/complaints/{id}/review` → `evidence_report.build` already returns, for
one complaint, in one read:

- **every model that ran**: `model_name`, `summary_verdict`, `confidence`,
  `status`, **`duration_ms`**, `error_message`
- the decision, refund amount, explanation, and `reasoning_lines`
- every photo attempt with `capture_source` and its `quality_report`
- the conversation, including **`llm_model` and `llm_routing`** (which records
  whether the LLM routed it or the deterministic fallback did)
- `package_stages` and the dispatch→delivery→complaint `chain`
- trust blocks for customer, restaurant and delivery partner

And the tables behind it already persist what matters.
`model_inference_results` carries `complaint_id`, `model_name`, `model_version`,
`status`, `duration_ms`, `confidence`, `similarity_score`, `error_message`,
`created_at` on **every** run.

Also already present: `/admin/refunds`, `/admin/audit-logs`,
`/admin/escalations`, `/admin/conversations`, `/admin/trust/...`.

**So the roadmap line "trace one complaint end to end — currently impossible"
is wrong.** It is possible, and it is in the admin console. What is missing is
the operational layer *around* it.

---

## 3. The five real gaps

### 3.1 Logs cannot be tied to a complaint 🔴

There are 20+ `logger.exception(...)` call sites. None carry a complaint id. In
production a stack trace will arrive with no way to find the complaint it broke,
even though the database knows everything about that complaint.

**Fix.** `request_id` and `complaint_id` as `contextvars`, set by middleware and
bound whenever a complaint enters scope; `structlog` with the contextvars
processor so *every* line carries both without the call sites changing.

**The non-obvious part, and the reason not to copy a tutorial:** request-scoped
tracing is insufficient here. A complaint's life spans many requests over days —
intake, photo capture, retakes, verification, decision, refund, appeal. So
`complaint_id` is the primary correlation dimension and `request_id` is
secondary. Most FastAPI logging guides have this the other way round.

### 3.2 Failures before the database write leave no trace 🔴

`verification_pipeline.run_verification` catches a detector failure, logs it,
and writes a `FAILED` row — that path is sound. But a failure *earlier* (storage
read, image decode, a model that will not load, OOM) leaves nothing anywhere:
no row, and a log line with no correlation.

**Fix.** 3.1 plus Sentry. These are exactly the errors that are invisible until
a user reports them.

### 3.3 There is no time dimension anywhere 🔴

`/admin/metrics` returns **lifetime counts only** — total orders, complaint
counts by status, total refunded. Nothing is bucketed by time, and no latency or
confidence is aggregated at all.

Concretely: **two models were swapped today**, and the 512 foreign-object model
is expected to be ~2.15× faster. There is no way to confirm that in production,
even though `model_inference_results.duration_ms` has been recorded on every run
since the system was built.

**Fix.** Aggregate queries over `model_inference_results`, grouped by
`model_name` and `created_at` bucket: p50/p95 `duration_ms`, failure rate, mean
confidence, and the confidence *distribution* — the last one matters because
§6 of `MODEL_SELECTION.md` notes `conf_high = 0.65` was never tuned against a
measured distribution, and this is what would tune it.

No new table and no new instrumentation. This is a read.

### 3.4 LLM cost and tokens are discarded 🟠

Groq returns `usage` in every response; it is thrown away. `conversation_messages`
stores `llm_model` and `llm_routing` but no tokens, cost or latency.

**Fix.** Capture `usage` in `_request`, persist tokens and latency, derive cost
from a per-model rate table.

Note: **fallback rate is already derivable** from `llm_routing` — that is a
query, not instrumentation. Only tokens, cost and latency are genuinely missing.

### 3.5 Nothing is visible outside the complaint path 🟡

No counters for auth failures, rate-limit rejections, demo-playground usage, or
model load time at startup. The last one matters: `ML_RETRAINING_NOTES` §5.4
warns the first DINOv2 download can unfairly expire a capture token.

---

## 4. Proposed order of work

Each step is independently useful and independently shippable.

### Step 1 — Correlation (gaps 3.1, 3.2) ✅ DONE 2026-12-05

- `backend/core/observability.py`: contextvars, `bind_complaint()`,
  `new_request_id()`, structlog configuration, an OTel-shaped `stage()` context
  manager recording name / attributes / status / duration.
- Middleware in `backend/main.py`: assign or accept `X-Request-ID`, bind it,
  return it on the response.
- Sentry init behind `SENTRY_DSN`, off when unset, with `send_default_pii=False`.
- `bind_complaint()` at the handful of entry points that take a `complaint_id`.

**No existing log call sites change.** They inherit the context.

**Acceptance:** one `grep` on a `complaint_id` returns every line from intake to
refund, across requests. **Met.**

#### What shipped

| file | what |
|---|---|
| `backend/core/observability.py` | contextvars, `bind_complaint`, `stage()`, structlog config, Sentry, `CorrelationMiddleware` |
| `backend/core/config.py` | `LOG_LEVEL`, `LOG_JSON`, `SENTRY_DSN` |
| `backend/main.py` | configure before the app exists; middleware outermost; a correlated 500 handler |
| `backend/services/complaint_service.py` | `bind_complaint` at creation and in `_analyse_and_decide`; `stage()` round the pipeline |
| `tests/test_observability.py` | 27 tests |

`structlog==26.1.0`, `sentry-sdk==2.77.0` — versions read back from the venv
after installing, not guessed. Suite: **229 passed**.

**No existing log call site changed.** `foreign_pre_chain` applies the
correlation processor to records from plain `logging.getLogger(__name__)`, so
all twenty-odd `logger.exception` calls gained both ids untouched.

#### Two bugs found by measuring rather than assuming

Both were real, both are now regression-tested.

1. **An unhandled 500 produced no correlated log line at all.** Starlette's
   `ServerErrorMiddleware` is always outermost, so an exception is re-raised
   straight past `CorrelationMiddleware` and the 500 it writes never passes
   through the send wrapper. The single failure a reader most needs to trace
   was the one leaving no trace. Fixed with an explicit `except` that logs and
   re-raises untouched.

2. **The exception handler read `request_id` as `None`.** It runs from
   `ServerErrorMiddleware`, which is *after* the middleware's `reset`. The id
   is now also written to `scope["state"]`, which outlives the context, and
   `request_id_of(request)` prefers it.

A third was avoided by reading Starlette rather than following the usual
recipe: `@app.middleware("http")` uses `BaseHTTPMiddleware`, which runs the app
in a separate anyio task with a *copy* of the context — so a `bind_complaint()`
in the service layer would have been invisible. `CorrelationMiddleware` is pure
ASGI and runs in the same task.

#### A note on verifying this

A full-suite run reported 26 failures and genuine 500s on
`/api/customer/orders`. The cause was two pytest processes sharing one SQLite
database, because a second run was started while the first was still going —
not the code. Two clean runs then agreed at 229 passed. Worth recording: this
suite cannot be run concurrently with itself.

### Step 2 — The aggregate read (gap 3.3) ✅ DONE 2026-12-05

- `backend/services/telemetry_service.py`: time-bucketed aggregates over
  `model_inference_results`, `complaint_decisions`, `refund_transactions`,
  `conversation_messages`.
- Extend `/admin/metrics` with a `window` parameter (24h / 7d / 30d / all),
  keeping the current lifetime fields so nothing breaks.
- Per-model panel in the admin console: p50/p95 latency, failure rate,
  confidence histogram.

**Acceptance:** the foreign-object latency drop from the 512 swap is visible,
and the confidence histogram is good enough to argue about `conf_high`. **Met**
— though both need production traffic to say anything; the panel reports what
is there, and today that is test data.

#### What shipped

| file | what |
|---|---|
| `backend/services/telemetry_service.py` | windowed aggregates: latency percentiles, confidence histogram, verdict mix, LLM routing share, refunds, volume |
| `backend/api/admin.py` | `GET /admin/telemetry?window=24h\|7d\|30d\|all` |
| `alembic/versions/…b1c4e7a93f21…` | indexes on `model_inference_results.created_at` and `complaint_decisions.decided_at` |
| `frontend/.../admin/TelemetryPanel.tsx` | the **Models** tab in the admin console |
| `tests/test_telemetry.py` | 26 tests |

Suite: **255 passed**. `tsc --noEmit` clean. Migration applies *and* reverses,
verified against a scratch SQLite database.

#### Decisions worth keeping

**`/telemetry` is separate from `/metrics`.** The existing endpoint answers
"how big is this deployment" with lifetime counts and is cheap. This one scans
a window of inference rows. Merging them would make every dashboard poll pay
for both, so the lifetime fields were left exactly as they were.

**Percentiles are computed in Python, not SQL.** `percentile_cont` is
Postgres-only and SQLite is the local and test database. A SQL version would
mean two code paths and a metric that differs between environments — the worst
property for a number whose whole purpose is comparison over time. The row
count is bounded by complaint volume, not request volume.

**Failed runs are counted but excluded from the percentiles.** A failure
records `duration_ms` 0.0 by convention (`verification_pipeline._failed_run`),
and averaging those zeros in would make a broken model look like the fastest in
the system. Regression-tested.

**An unknown `window` falls back rather than 422s**, and the response names the
window it used. A dashboard that errors on a stale bookmark is worse than one
that shows the default.

**`fallback_rate` is `None`, not `0.0`, when nothing was routed.** "No
conversations yet" and "the LLM never failed" are different facts, and a chart
showing 0% for the first is a lie. Same rule for empty latency series: `—`,
never `0 ms`.

**The LLM routing share needed no new capture.** `complaint_conversations.
llm_routing` already stores `source: "llm" | "fallback"`, so fallback rate was
a query. Only tokens, cost and latency remain genuinely missing — step 3.

#### Colour, against the locked palette

`decision` (purple `#8B5CF6`) marks only the band at or above
`CONFIDENCE_THRESHOLD_HIGH` in the histogram, because that is precisely the
range in which the system decides by itself. It is used as a surface and never
as type, since the measured contrast fails AA on all three grounds. Everything
else is forest and beige, and the panel is in the records register — hairline
rules, dense rows, `figure-mono` so columns align.

#### Four bugs found by running it

Each of these parsed and imported cleanly and failed only when a query or a
render actually ran.

1. **`ConversationMessage.llm_routing` does not exist.** `llm_routing` is a
   **JSON** column on `ComplaintConversation`. The first version queried the
   wrong table *and* assumed a string.
2. **`ComplaintDecision` has `decided_at`, not `created_at`.** It timestamps
   the decision, not the row.
3. **`apiFetch<T>` returns the parsed body, not a `Response`,** and prefixes
   `/api` itself — so `res.ok` was a type error and the path was doubled.
4. **A test assumed `sample_complaint["complaint_id"]`;** the fixture returns
   `id`.

The lesson is the one behind having written tests that hit a real database at
all: three of the four were wrong *names*, which no amount of reading the code
would have caught as reliably as executing one query.

### Step 3 — LLM telemetry (gap 3.4) ✅ DONE 2026-12-05

- Capture `usage` in `llm_orchestrator._request`; persist tokens and latency;
  cost from a rate table.
- Surface fallback rate (already derivable) beside cost per complaint.

### Step 4 — `/metrics` and the rest (gap 3.5) ✅ DONE 2026-12-05

- `prometheus-client` text endpoint, admin-gated or on a separate port.
- Counters for auth failures, rate-limit rejections, demo usage; a startup
  gauge for model load time.

#### What shipped, steps 3 and 4

| file | what |
|---|---|
| `backend/services/llm_orchestrator.py` | `usage` captured off every Groq response; `estimate_cost_usd`; latency timed |
| `backend/api/chat.py` | tokens, latency and cost persisted into the existing `llm_routing` JSON — **no migration** |
| `backend/core/metrics.py` | private registry, `MetricsMiddleware`, route-template labels, model-load gauges |
| `backend/core/config.py` | `GROQ_COST_PER_MTOK_IN/_OUT`, `METRICS_TOKEN`, `WARM_MODELS_AT_STARTUP` |
| `backend/main.py` | `GET /metrics`, the warm-up startup hook |
| `backend/ai_adapters/model_registry.py` | `warm()` — loads all four and records each load time |
| `frontend/.../TelemetryPanel.tsx` | tokens, call latency and cost in the assistant card |
| `tests/test_metrics_and_llm_usage.py` | 24 tests |

`prometheus-client==0.26.0`, version read from the installed package.

#### Decisions worth keeping

**Cost is `None` until a rate is configured, and that is the default.** The
published price could not be confirmed against Groq's own pricing page —
third-party trackers said $0.075/$0.30 per Mtok while Groq's launch post said
$0.10/$0.50. Token counts are exact; cost is an estimate from
`GROQ_COST_PER_MTOK_IN/_OUT`, and unset it reports nothing rather than a figure
that reads as free. Cost is rounded to 8 decimals because one routing call
costs a fraction of a cent and 4 would report every one as zero.

**Usage went into the existing `llm_routing` JSON, not new columns.** The
aggregates already read that column in Python — JSON extraction differs between
SQLite and Postgres — so a migration would have bought nothing a dict does not
already give.

**Counters are recorded in one middleware, not at each call site.** The
alternative was editing `auth.py` for failed logins, the rate-limit handler for
rejections and `demo.py` for playground usage: three places to keep in step,
each easy to forget when a fourth appears. The middleware sees every status, so
a new endpoint is counted the day it is added.

**Labels are route templates, never raw paths.** A counter labelled with the
path gains a series per complaint id, which is the standard way to take down a
metrics backend. `scope["route"]` gives the template; where it cannot (a 404),
id-shaped segments are masked.

**`/metrics` is disabled until `METRICS_TOKEN` is set.** The first attempt fell
back to `require_roles` when no token was configured — which was wrong twice
over: a scraper cannot hold a session cookie, so it gated the endpoint against
its only client, and `role_checker` resolves `current_user` through `Depends`,
so invoking it by hand raised `TypeError`. Now: no token means 503 with an
instruction, a wrong token means 401, and there is no path that serves the body
without a credential. Compared with `secrets.compare_digest`, since a check
that returns on the first wrong byte leaks the token's prefix to anyone who can
time it.

**Business aggregates are deliberately absent from `/metrics`.** Latency per
model, confidence distributions and refund totals stay at `/admin/telemetry`
behind the admin role. Refund figures are not infrastructure telemetry.

**`warm()` closes a Phase 5c roadmap item too.** Adapters load lazily, so
without it the first real complaint pays the cost — and
`ML_RETRAINING_NOTES` 5.4 records that the first DINOv2 download can take long
enough to expire a capture token, failing an honest customer for a reason they
cannot see. Off by default (`WARM_MODELS_AT_STARTUP=false`) so the test suite
does not load ~1 GB it may never use. A model that will not load is logged and
skipped, and its `foodguard_models_ready` gauge goes to 0 — three working
detectors beat a service that refuses to boot.

#### One caveat for the hosted deployment

With more than one worker process each keeps its own counters, so a scrape hits
whichever worker answers and the numbers appear to jump backwards. The fix is
`PROMETHEUS_MULTIPROC_DIR` on a writable shared volume. This is the same shape
of problem as the in-process demo scheduler already noted in ROADMAP Phase 5.

---

## 5. Deliberately out of scope

- **OpenTelemetry collector + Jaeger/Tempo.** The right standard, but a
  collector and backend are more infrastructure than one app needs at
  $10–20/mo, and auto-instrumented HTTP spans would mostly restate what the
  access log already says. The valuable spans are the pipeline stages, which
  step 1 writes by hand anyway — in an OTel-compatible shape, so the exporter
  is a later config change.
- **Grafana/Prometheus server.** `/metrics` is cheap to expose and someone else
  can scrape it. Running the stack is not Phase 5a.
- **A second timeline UI.** It exists. See §2.
- **Log shipping.** JSON to stdout is correct for a container; whoever hosts it
  collects stdout.

---

## 6. Risks

| risk | mitigation |
|---|---|
| Structured logging leaks PII into logs | Never bind customer names, emails or addresses — ids only. `send_default_pii=False`. The §2 audit shows ids are sufficient, since the database holds the detail. |
| `/metrics` exposes business data unauthenticated | Admin-gate it or bind it to a separate internal port. Refund totals are not public. |
| Aggregate queries get slow | `model_inference_results.complaint_id` is indexed; `created_at` is not. Add an index with the window queries, in the same migration. |
| Sentry sends complaint text off-site | `send_default_pii=False`, and scrub `raw_detections` and message bodies in `before_send`. |
| Instrumentation changes behaviour | `stage()` must never raise. Wrap and swallow; a telemetry bug must not fail a refund. |

---

## 7. What this does not fix

Observability measures what the system does; it cannot measure what it never
attempts. The gap named in `MODEL_SELECTION.md` §6 stands: **nothing measures a
fabricated claim wrongly reaching `APPROVED`**, which is what the system is
named for. Step 2's confidence distributions are the closest this phase comes,
and they are an input to that work rather than the work itself.
