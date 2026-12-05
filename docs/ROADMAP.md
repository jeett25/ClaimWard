# FoodGuard — Execution Roadmap

**Working branch: `v2`.** `main` stays at `ca2caa4` as the revert point. All
phase work lands on `v2` or branches off it.

Phases are sequential. **Reordered 2026-12-02: the ML track moved ahead of
hosting, so there is exactly one deploy, of the finished system.**

That ordering is the right way round for a reason beyond saving a deploy. The
ML phase replaces the headline numbers — the three task-level metrics displace
the 0.34 mAP story, and dropping the under-10-instance classes changes the
class set. Hosting first would mean publishing numbers and a README you are
about to rewrite, then doing it again.

The cost is honest: nothing is hosted and nothing can be sent to anyone until
the ML work lands, and retraining four models on Colab/Kaggle without a local
GPU is the longest, least predictable phase. Phase 6 (applications, cold
emails) is gated behind it. **If the ML track stalls, host what exists rather
than letting Phase 6 wait indefinitely** — a hosted demo with honest 0.34 mAP
beats an unhosted repo with 0.55, which was the original reasoning and still
holds as a fallback.

Status: `[ ]` not started · `[~]` in progress · `[x]` done

---

## Phase 0 — Protect the irreplaceable data ✅ ALREADY DONE

Verified 2026-12-01. Kept in the roadmap as a record so it is not re-raised.

- [x] **`data/siamese/` is held on two devices.** 889 MB, 120 hand-shot
      photographs across 10 orders. No public dataset of this kind exists and
      nothing in the repo regenerates it, so this matters — but it is covered.
- [x] **`ROBOFLOW_API_KEY` is stored outside the repo**, and a replacement can
      be issued from the Roboflow dashboard at any time.
- [x] **All three Roboflow projects confirmed present** — `fraud-v2-gcy48` v6,
      `spill-mcspt` v3, `insect-kuend` v1.

> Still worth knowing: `data/siamese/` is gitignored for size, so **git is not
> one of those two copies.** Everything in `backend/siamese/data/` is derived
> from it — lose the images and the tamper verifier can never be refit,
> re-tuned or extended, only run with the coefficients already committed. Keep
> the second copy current when the 30 new orders are shot in Phase 4 (ML).

See `PROJECT_REFERENCE.md` §10 for the full recoverability table.

---

## Phase 1 — Correctness & deployment safety ✅ COMPLETE

Everything here is either a live bug or a prerequisite for hosting.

### 1a. Deployment safety config ✅ DONE

Landed 2026-12-02. Kept here as a record of what was decided and why.

- [x] **`SECRET_KEY` fail-fast, rejecting the known default by value.**
      `backend/core/config.py` no longer has a hardcoded fallback. A
      `field_validator` refuses three cases with distinct messages: unset, under
      32 characters, and any value in `BLOCKED_SECRET_KEYS`.
      **Why by value and not by presence:** the key in the working `.env` was
      verified to be byte-identical to the one committed in `.env.example`,
      because `docs/SETUP.md` said the example worked. A presence-only check
      would have passed a key published on GitHub.
- [x] **Key rotated.** A fresh 64-character key is in the local `.env`;
      `.env.example` now ships `SECRET_KEY=` blank with the generate command in
      a comment; `docs/SETUP.md` tells readers to generate their own. The old
      string stays blocklisted so a stale deployment holding it cannot boot.
- [x] **`COOKIE_SECURE` from environment** (`backend/api/auth.py`), plus
      `ENVIRONMENT` and a `model_validator` that refuses, when
      `ENVIRONMENT=production`: `COOKIE_SECURE=false`, a `*` CORS origin
      alongside `allow_credentials=True`, and any plain-`http://` CORS origin
      (a secure cookie is never sent to one, so login would silently fail).
- [x] **`CORS_ORIGINS` from environment** (`backend/main.py`). Declared as a
      comma-separated **string** with a `.cors_origins` parsing property, not
      `list[str]`: pydantic-settings parses a complex-typed field from the
      environment as JSON *before* validators run, so `list[str]` would demand
      `CORS_ORIGINS=["http://a"]` in `.env` and raise on anything else.
- [x] **`delete_cookie` mirrors `set_cookie`.** Both now use one
      `_cookie_attrs()` helper, so they cannot drift. Previously logout emitted
      a bare expiry with no `samesite`/`secure`, which some browsers decline to
      match against the original — leaving the user holding a valid session
      token after being told they had logged out.
- [x] **`frontend/next.config.js` reads `BACKEND_URL`** — *not in the original
      plan; found while tracing.* The roadmap said hardcoded CORS was what broke
      a hosted frontend. It is not: `frontend/src/lib/api.ts` calls a
      same-origin `/api` path and `next.config.js` rewrites it to the backend
      **server-side**, so the browser never makes a cross-origin request and
      CORS is not exercised at all in normal use. The real hosting blocker was
      the hardcoded `http://127.0.0.1:8000` rewrite target. `CORS_ORIGINS` was
      still done, since it covers direct API access and `/api/docs`.
      Added `frontend/.env.example`.

> **Suite verified: 81 passed in 21.9s** (2026-12-02), the expected baseline.
> Still worth doing by hand, since no test covers them: the four `SECRET_KEY`
> cases, the `Set-Cookie` attributes under both `ENVIRONMENT` values, and a
> logout that actually clears the cookie.
>
> Running the suite also surfaced a **regression from the 2026-12-01 cleanup,
> unrelated to 1a** — 12 tests failing because `data/ingredients_merged/data.yaml`,
> the 104-class detector list, was deleted with its gitignored directory. Fixed
> in `6e7c3a8` by recovering the names from `best.pt` into the committed
> `backend/ingredients_detect/classes.yaml`. See PROJECT_REFERENCE.md.

### 1b. Database ✅ DONE

- [x] **Alembic, and `Base.metadata.create_all` removed — one atomic change.**
      `alembic.ini` + `alembic/env.py` + an initial revision covering all 25
      tables. `backend/main.py` no longer creates tables at import.
      - `env.py` takes the URL from the app's own settings via
        `normalise_database_url()`, and `alembic.ini` ships **no**
        `sqlalchemy.url`. A URL in the ini file would drift from the one the app
        serves, and migrations applied to a different database than the one
        being served is the worst version of this bug.
      - `compare_type` and `compare_server_default` on, so a widened
        `Numeric(10,2)` is caught rather than silently ignored.
      - `render_as_batch` for SQLite, which cannot `ALTER COLUMN`.
      - `tests/conftest.py` now calls `create_all` itself. It had been getting
        the schema as a *side effect* of importing `backend.main` during
        collection; removing that call without this would fail every test with
        "no such table".
      - **Verified:** upgrade creates all 25 tables; a second
        `--autogenerate` comes back **empty** (so the revision matches the
        models exactly); `downgrade base` leaves only `alembic_version`;
        **81 tests pass in 21.2s.** Fidelity checked by hand against
        `entities.py` — 21/21 `Numeric` columns with precision intact, 20/20
        `ondelete="CASCADE"`, both named `UniqueConstraint`s preserved.
      - Generated against an empty scratch SQLite because Postgres was not
        running. This is sound: autogenerate renders column types from the
        models' metadata, and against an empty database every table is simply
        "new", so the revision is dialect-agnostic.
- [x] **`backend/Dockerfile`**: `CMD` now runs `alembic upgrade head` before
      uvicorn, and the migrations are copied into the image. Its inline,
      **unpinned** pip list — which had drifted from `requirements.txt` and
      would let a rebuild resolve a `torch` the pinned `ultralytics` was never
      tested against — is replaced by a new pinned `requirements-backend.txt`.
      That file drops `pandas`, `scikit-learn` and `pytest` from the production
      image after checking the request path does not import them (the package
      verifier applies its fitted coefficients with plain `math`), and installs
      **both** OpenCV distributions at the same pinned version, since
      installing only the headless one lets pip resolve `opencv-python`
      unpinned as an ultralytics dependency.

> **⚠️ Operational note for an existing database.** A database that already has
> tables from the old import-time `create_all` must be `alembic stamp head`,
> **not** `alembic upgrade head` — upgrade would try to create tables that
> exist and fail. `alembic current` distinguishes the two cases. Documented in
> `docs/SETUP.md` §3b.

- [x] **SQLite production path removed, 2026-12-02.** First deferred to the
      hosting phase, then done immediately on review: the default was already
      **dead code** — `.env` points at Postgres and `tests/conftest.py` sets
      its own URL — so removing it changed no behaviour, and with the ML track
      now ahead of hosting the deferral would have left it untouched for
      months. `DATABASE_URL` has no default and a validator that explains how
      to set one. `.env.example`, `docs/SETUP.md` (Option C deleted) and
      `COMPLAINT_SYSTEM_DESIGN.md` §15 updated. **SQLite stays in
      `tests/conftest.py`**, permanently and deliberately.
      `foodguard.db` was **not deleted** — it holds 28 complaints, 18 orders
      and 12 refunds from real runs. Renamed `foodguard.db.legacy-20261202`
      and gitignored. It has 20 of the current 25 tables, so it predates the
      complaint-conversation work and current code cannot load it; safe to
      delete whenever you like. 81 tests pass.
- [ ] Follow-up: the money and concurrency tests should eventually run against
      Postgres in CI, since SQLite exercises neither `NUMERIC(10,2)` precision
      nor real row locking — the two reasons for switching. Not blocking.

### 1c. Product logic ✅ DONE

- [x] **Whole-order refund — closed as NOT a bug, 2026-12-02.** Recorded here
      as "the largest financial inconsistency in the system"; on review the
      framing was wrong. A photograph of a spill inside a bag cannot say which
      containers leaked or what the leak reached, so the premise that one line
      was affected is itself unsupported by the evidence. Same for a
      contaminant and for a package opened in transit.
      **The rule, now written down:** refund proportionally when the evidence
      *identifies* the affected item; refund the whole order when it cannot.
      Documented in `decision_engine`'s module docstring, at each of the three
      whole-order branches, and as a table in `COMPLAINT_SYSTEM_DESIGN.md` §6.
      Pinned by tests in both directions — the whole-order branches look like
      an oversight beside the proportional one and would otherwise be "fixed"
      by a later reader. Delivery fee needed no change:
      `refundable_amount == total_amount` already.
- [x] **`fault_party` on `refund_transactions`.** Attribution was computed,
      used for the trust ledger, then discarded before the refund was written —
      so the system could say a courier was at fault but not which refunds to
      charge back to couriers. New `FaultParty` enum, nullable column, threaded
      through both call sites and surfaced in the admin refund list.
      **Nullable with no backfill, deliberately:** `NULL` means "not recorded",
      `"NONE"` means the evidence attributed nobody. An admin override naming
      no party records `NULL` rather than defaulting to `RESTAURANT` — the
      trust-event branch does assume restaurant fault on an approval, but that
      assumption does not belong where a wrong party is a mis-charge. Making it
      mandatory on an approval belongs in Phase 2a's review screen.
- [x] **Rate limiting (`slowapi`).** `/auth/login` 5/min, chat `reply` 20/min,
      per IP. Login matters doubly because Argon2id is deliberately slow, which
      makes an unthrottled login a CPU-exhaustion vector as well as a
      credential-stuffing one. `Retry-After` and `X-RateLimit-*` enabled —
      slowapi omits them by default, leaving a throttled client with no idea
      when to retry.
      ⚠️ **Gotcha worth remembering:** the disable flag is
      `FOODGUARD_RATELIMIT_ENABLED`, **not** `RATELIMIT_ENABLED` — slowapi
      reads a key of that exact name from the environment itself and uses the
      raw string, so `RATELIMIT_ENABLED=false` sets `limiter.enabled` to the
      *string* `"false"`, which is truthy and silently leaves limits on.
      Limits are off for the suite (which logs in dozens of times from one
      address) and `tests/test_rate_limiting.py` turns them on for itself, so
      the control is actually exercised rather than merely configured.
      **Known limitation:** `get_remote_address` reads `request.client.host`,
      which behind a reverse proxy is the proxy — so all traffic through one
      proxy shares a bucket until the hosting platform's forwarded headers are
      configured and trusted. Revisit in Phase 5; trusting a client-settable
      header before then would let anyone bypass the limit by spoofing it.
- [x] **Groq circuit breaker**, and `GROQ_TIMEOUT_SECONDS` 20s → 8s. The gap
      was never a *failed* call — that raises and the deterministic fallback
      handles it correctly — but a *slow* one: `_request` runs synchronously in
      the handler, so a reachable but unresponsive Groq blocks a worker thread
      for the full timeout per complaint, and FastAPI's threadpool is bounded,
      so enough concurrent complaints stall logins and admin screens too. Three
      consecutive failures open it for 60s, `is_available()` returns False, and
      the fallback engages immediately; one success closes it. Per-process by
      design — shared state in Redis is not worth it for something whose worst
      case is one extra slow request per worker.

> **Phase 1 complete. 92 tests pass** (from 81 at the start of the phase).

## Phase 2 — Human-in-the-loop & trust governance *(2a–2d complete; 2e open)*

Two related things: letting a dissatisfied customer reach a person, and letting
any party contest their trust score.

> **Escalation routes on the strength of the case, not on persistence.** The
> original plan here was "rejected twice → human", which on review routes on the
> wrong signal: a `REJECTED` verdict means the models were *confident*, the retry
> *added* evidence, and pressing on is free to the customer. The engine already
> escalates on the signal that predicts a wrong answer — its own uncertainty, via
> 9 existing `MANUAL_REVIEW`/`ESCALATED` paths. A confident second rejection is
> instead routed by **stake and standing**, with the verdict and full reasoning
> shown first. See `COMPLAINT_SYSTEM_DESIGN.md` §7.

### 2a. Complaint escalation ✅ DONE

- [x] **The retry loop itself — implemented 2026-12-03.** §7 had specified it
      since the design was written and none of it was wired: `attempt_count` was
      set to 1 and never incremented, and the conversation was marked
      `COMPLETED` on **any** verdict, so a second rejection in one conversation
      was impossible. A retry now reuses the same complaint via
      `complaint_service.process_retry_photo`, sits in the new **open** status
      `AWAITING_RETRY`, may correct its description, and still faces the
      duplicate, scene-consistency and quality gates.
      `max_retries_before_escalation` (default 2) is finally read.
- [x] **Deferred scoring — a non-final rejection carries no penalty.** It writes
      a zero-delta `RETRY_OFFERED` row instead of `CLAIM_PROVEN_FALSE`, so the
      ledger stays complete while a claim in progress moves nobody's score. The
      commonest cause of a genuine claim failing is a poor photograph, and
      charging −18 to a customer who turns out to be right then needing an admin
      to undo it is worse than waiting. Mirrors the existing `PENDING_REVIEW`
      treatment. **Consequence:** trust is identical on attempt 2, so any rule
      gating the retry must key off the verdict and stake, never a re-read of
      trust.
- [x] **Routing by stake and standing — implemented 2026-12-03** in
      `backend/services/escalation_service.py`. Food-safety and `MAJOR` claims
      always reach a person; so does a claim at or above
      `escalation_refund_threshold` (300), or a customer at or above the trust
      floor (70). Otherwise the grievance address, if one is configured.
      `attempt_count` is deliberately **not** consulted: being rejected twice is
      the precondition for being here, not a qualification.
      Eligibility is **frozen on the complaint** at decision time
      (`complaints.human_review_eligible`) rather than recomputed on read — the
      customer was told the route was open, and that promise must not evaporate
      because their score moved.
- [x] **Request caps, and the testing toggle.** One per complaint,
      **unconditional**; plus one per customer per `human_request_window_days`
      (7), switchable off via `human_request_limit_enabled` so the flow can be
      exercised from one account. Defaults to enforced. A test asserts the
      per-complaint cap still holds while the toggle is off, so the test
      configuration cannot permit something production would not.
      `POST /customer/complaints/{id}/request-review` enforces eligibility
      server-side — the frontend not drawing a button is not a rule — and a
      refusal returns its reason in plain language.
- [x] **No unenforceable SLA.** The 48-hour promise is deliberately absent from
      the code; the queue will show each item's age instead. Software asserting
      a commitment nothing enforces is worse than an honest silence.
- [x] **Grievance address**, `grievance_contact_email`, empty by default. With
      no address the message omits the route entirely rather than inventing one:
      an unmonitored address is a promise that will be broken.
- [x] **Admin review queue and screen — 2026-12-03.**
      `GET /admin/escalations` lists `ESCALATED` + `MANUAL_REVIEW`
      **oldest first** (newest-first starves the items someone has actually
      been waiting on) with `age_hours` per row, and flags which route brought
      each one in: the customer asked after a confident rejection, or the
      models could not decide. `GET /admin/complaints/{id}/review` is one read
      giving the transcript, **every** photo attempt (not just the one that
      produced the verdict), each model's raw output, and all three parties'
      trust scores with their confirmed-fault rates.
      New route `frontend/src/app/admin/escalations/page.tsx`, linked from the
      admin header — not a seventh tab in the already 902-line `admin/page.tsx`.
      ⚠️ **§8 rule 5 boundary:** the evidence half reuses
      `evidence_report.build`, the *same* builder the customer's own
      explanation uses, so the two cannot drift. Trust is therefore composed
      **in the admin router only** — the shared builder never learns a score
      exists, so no present or future code path can leak one to a customer.
      A test asserts no customer-facing payload contains a score, band or
      fault rate.
- [x] Approve / reject / override with a mandatory reason → `AdminAuditLog`.
      **Already existed** (`admin.py` override endpoint); verified rather than
      rebuilt.
- [ ] Update `COMPLAINT_SYSTEM_DESIGN.md` §7 in the same commit so the doc does
      not drift. Doc drift is what made `IMPLEMENTATION_STATUS.md` worthless.
- [ ] **Decide: cross-order complaint throttling.** Today a customer between
      score 100 and the High Risk floor at 50 can file unlimited complaints
      across *different* orders — the per-order gates only stop a second
      complaint on the *same* order. With −18 per disproved claim that is three
      strikes before anything tightens, which may well be the intent (design
      §7: "repetition is handled by the trust ledger, not by locking the
      order"). **Confirm it is deliberate, or add a velocity cap.** Recorded
      because it is a policy choice, not obviously a bug.

### 2b. Periodic score refresh ✅ DONE

Implemented 2026-12-03 in `backend/services/score_refresh_service.py` plus
`scripts/apply_score_refresh.py`.

- [x] **Two admin settings**, live with no redeploy:
      `score_refresh_interval_days` (90) and
      `score_refresh_recovery_points` (15).
- [x] **Decay toward 100, never a reset.** `new = min(100, current + step)`.
      A hard reset would make the ledger gameable — offend, wait out the
      interval, repeat — because although `fraud_events` survives, the
      *derived* score is what gates decisions, so a reset is functionally
      amnesia. Verified end to end: 46 → 61 (full step), 92 → 100 (clamped to
      +8), 100 → no row at all.
- [x] **A `PERIODIC_REFRESH` row per refreshed subject.** Every score stays
      explainable by the rows behind it; a score that moved with no row is one
      nobody can audit. Subjects already at 100 are skipped entirely, since a
      ledger full of zero-delta refreshes buries the rows that matter.
- [x] **No new column for "last refreshed".** Derived from the newest
      `PERIODIC_REFRESH` row per subject — `fraud_events` is append-only and
      already indexed on `(subject_type, subject_id, created_at)`, and a
      cached column could disagree with the history it summarises. **So 2b
      needed no migration.**
- [x] **Recovery is earned, not waited out** *(added 2026-12-03)*. A subject is
      skipped unless they have a `CLEAN_ORDER` more recent than their last
      penalty. Without this the refresh silently undoes the account-cycling
      defence — an account docked −35 would be handed +15 ninety days later
      having done nothing. A decay that time alone unlocks is an expiring
      penalty, not rehabilitation.
- [x] **Idempotent within an interval**, which is what makes it safe to point
      an at-least-once platform scheduler at. Proved by running the script
      twice: the second run refreshed 0.
- [x] **Never refreshes a subject mid-dispute** (`ESCALATED` /
      `MANUAL_REVIEW`). Refreshing someone under review moves the number a
      reviewer is currently reading, and could lift them out of the band that
      caused the escalation while it is still open. Customers match directly;
      restaurants and couriers match through the order, since a complaint names
      a customer but implicates the other two only via the order.
- [x] **The confirmed-fault rate is unaffected by a refresh**, asserted by a
      test. `summarise` counts faults from the full ledger and orders from the
      order table, so neither depends on the cached score — which is the
      property that makes a recovering score safe to show an admin beside the
      fault rate.
- [x] **A script, not an in-process scheduler.** APScheduler fires once *per
      worker*, so a two-worker deployment would refresh everyone twice, each
      writing its own ledger row. Lazy-on-read was also rejected: it writes
      ledger rows during a `GET`. `--dry-run` and `--verbose` included; the
      platform scheduler is wired in Phase 5.
- [ ] ⚠️ **An open score *appeal* must also block a refresh.** Deferred to 2c
      on purpose: `score_appeals` does not exist yet, and writing the check
      against a table that is not there would be worse than a named gap. The
      hook is documented in `_has_open_case`'s docstring.

### 2c. Score appeals ✅ DONE

Implemented 2026-12-03: `ScoreAppeal` model, one migration, service, API and
admin queue.

- [x] **`score_appeals` table** — subject, the contested `fraud_event_id`
      and/or `complaint_id`, reason, status, decided-by, decision note,
      timestamps. `raised_by_user_id` is separate from the subject because a
      restaurant has several staff and the audit trail needs the person as well
      as the party. Migration round-trips and the drift probe is empty.
- [x] **Appeals target an event, never "my score."** §8 rule 5 stands with no
      amendment: you cannot appeal a number you are not allowed to see. The
      service **requires** a target — an appeal against nothing in particular
      *is* an appeal against the score — and refuses one naming another party's
      record with "could not be found", since "that is not yours" would confirm
      it is somebody's.
- [x] **All three roles**, via one router rather than three, since the rule is
      identical whoever appeals and three copies would drift.
      `appeal_service.subject_for_user` resolves the caller. This closes the old
      gap where restaurants could contest nothing.
- [x] **A restaurant sees its confirmed-fault count, not its score** — factual,
      already computed by `summarise`, and the thing it would actually dispute.
      A parametrised test asserts no appellant-facing response for **any** of
      the three roles contains a score, band or score_before/after.
- [x] **Admin queue** at `frontend/src/app/admin/appeals/page.tsx`, each appeal
      beside that subject's score, band, confirmed-fault rate and recent ledger
      rows. An appeal is a claim about history, so deciding one from the reason
      text alone would be deciding it blind.
- [x] **No new score-mutation path.** An upheld appeal reuses
      `fraud_score_service.adjust_manually`, leaving a `MANUAL_ADJUSTMENT` row
      plus an `AdminAuditLog` entry, so §8 rule 4 holds — only the rules engine
      and an admin adjustment ever move a score. Upholding *without* a new
      score is allowed: a complaint can be mishandled without the score being
      wrong.
- [x] **Rate-limited** — one open appeal per subject, plus
      `appeal_cooldown_days` (30) after a decided one. Without it a rejected
      appellant simply re-files, and appeals become the default path: the same
      reasoning as §7's no-human-button rule.
- [x] **Closes the gap left open in 2b:** an open appeal now blocks a score
      refresh. Refreshing a subject whose appeal is being read would move the
      very number the reviewer is weighing.

> **Not built: party-facing appeal UI.** The API is complete and tested for all
> three roles, but only the *admin* queue has a screen. Customers, restaurants
> and couriers can appeal over the API with no button to do it from. Deliberate
> — the plan scoped only the admin queue here — but the feature is not reachable
> by a real user until the Phase 3 UI pass adds the three forms.

---

### 2d. Velocity cap and the dead settings ✅ DONE

Implemented 2026-12-03.

- [x] **Cross-order velocity cap.** `complaint_velocity_cap` (3) over
      `complaint_velocity_days` (7), enforced as a fourth gate in
      `complaint_eligibility` beside the three per-order ones. 0 disables it.
      Blocks with its reason stated, per §7's pattern.
      **Only claims that were *not upheld* count.** A customer with four
      genuinely faulty orders in a week has a restaurant problem, not a fraud
      problem, and capping them would punish the victim of bad service — so
      `APPROVED`, `RESOLVED` and `GOODWILL_RESOLVED` are excluded. Claims
      still in flight *are* counted, or the cap could be outrun by filing
      faster than it can be decided.
      Still a backstop, not the mechanism: §7's "repetition is handled by the
      trust ledger" holds, and this only closes the window where a customer
      between 100 and the floor at 50 could file without any limit at all.
- [x] **`max_refund_percentage` wired** — the ceiling on an **automated**
      payout, via `decision_engine.apply_refund_cap` at the one boundary
      between deciding and acting, rather than inside the engine's ten return
      paths. **Admin overrides are deliberately exempt:** an override exists to
      handle what the rules got wrong, and a cap a human cannot exceed would
      defeat it. Default 100 changes nothing today; it becomes load-bearing in
      2e. When it bites, the explanation says so — a customer who expected 200
      and received 150 is owed the reason.
- [x] **`confidence_threshold_low` wired as a noise floor.** It has been in
      design doc §9's table since the beginning with **no readers**, so leaving
      it dead meant the doc was lying. A detector reporting a contaminant or
      spill at 0.02 has found noise, not a weak signal, and routing that to a
      person fills the queue with nothing — below the floor the detection is
      disregarded and the other evidence decides. It never turns low confidence
      into a rejection: the absence rule holds, so a disregarded detection
      falls through to the neat/safe check or to `MANUAL_REVIEW`. Pinned by a
      test.
- [x] **`auto_approve_threshold` deleted** rather than wired. No readers *and*
      no entry in §9's table, so nothing promised it did anything. Any
      leftover `application_settings` row is inert, since `get_all_settings`
      iterates `DEFAULTS`.

---

### 2e. Multi-line refunds ✅ DONE *(reduced scope, deliberately)*

Raised 2026-12-03 as "the chat only lets me pick one dish". Investigation found
the limitation was narrower than that and the defect was elsewhere.

**Not a model-selection problem.** `ModelRegistry.get_adapter_for_category`
maps *category* → model, so the selected item never chooses a model. N items
within one category is always exactly one model call.

**The defect was in the money.** `decision_engine` found several discrepancies
and then collapsed them with
`worst = max(discrepancies, key=...)` before computing an amount, so an order
with two shortfalls was refunded for one. Same with `unwanted[0]` on the
excluded-ingredient path. **Unrecoverable, not merely stingy:**
`complaint_eligibility` refuses a further complaint once
`refunded_amount > 0`, so the order closed permanently after the first partial
refund, and an appeal adjusts a trust score rather than a refund.

- [x] **`_total_proportional_refund`** sums across discrepancies, on all three
      paths that pay out: tamper-supported, unverifiable-but-trusted, and
      excluded-ingredient. `_line_price` is looked up per finding, so two
      dishes are each valued at their own price.
- [x] **One refund per *line*, not per finding.** Several short ingredients on
      one dish contribute that dish once — summing per finding would pay for
      the same burger twice, the opposite error to the one being fixed.
- [x] `worst` survives only for `ClaimMagnitude` and the explanation wording.
      It no longer decides an amount.
- [x] **Bounded** by `apply_refund_cap` (wired in 2d, which is why it was a
      prerequisite) and independently by `refund_service`'s atomic update
      enforcing Rule B. A test pins a capped multi-line total.

> **Multi-select deliberately NOT built.** `claimed_classes` filters findings by
> detector class, so dishes sharing a class are already covered, but a
> *different* dish in the same order is skipped and produces no finding —
> summing cannot recover it. Widening the selection would widen the
> "I can't see it, so it's missing" surface against an absence rule that
> already cannot prove absence, and `count_tolerance_percent` plus the trust
> gates were tuned for single-item claims.
> **Known limitation, accepted:** two *different* missing dishes on one order
> recover only one. One complaint stays one category, one model, one photo.

---

### The unfalsifiable claim — the project's real boundary

Recorded 2026-12-03 after discussion, because it is the question a reviewer
will actually ask and the answer is not in the code.

**Order 3 burgers, receive 3, hide 1, claim 2.** The restaurant photographs a
*sealed* bag, which carries no information about its contents. This is
unfalsifiable by construction: **no model solves it**, and no amount of
training data extracts information that was never captured. The trust ledger
mitigates repetition but does not answer "they made a new account".

Three real responses, in order of value:

- [ ] **Photograph the bag OPEN at dispatch.** The single highest-value change
      left in the project. The restaurant already takes exactly one dispatch
      photo — taken *before* sealing instead of after, one photo shows every
      item, and the claim becomes checkable with the detector that already
      exists. The chain becomes: open bag at dispatch (*what was packed*) →
      sealed at handover → sealed at delivery (tamper chain, unchanged).
      Needs a `DISPATCH_OPEN` evidence type; `OrderEvidence` already supports
      stages. **Also makes the 104-class detector far more defensible:** it
      stops being "guess what is in the customer's photo" and becomes "compare
      two photos of the same order".
- [x] **Account cycling — done 2026-12-03, and not by lowering the starting
      score.** The hole was arithmetic: at −20 against a 70 floor, a fresh
      account at 100 landed on 80 and could collect a **second** unprovable
      payout; only the third was refused. So a new account got two.
      The first claim is now **paid** — an honest newcomer is served
      immediately, with no reviewer involved — and the penalty is −35 while the
      account has under 3 delivered orders, landing it on 65: below
      auto-approve, above High Risk, so the *next* claim gets a person rather
      than a wall. The way back is clean orders at +1 each.
      Starting trust stays at 100 on purpose: "no history" is not "bad
      history", and a low start would also refuse an honest newcomer's minor
      goodwill claim. Refusing the first claim was also rejected — it
      escalates to a reviewer who would usually approve it anyway, buying queue
      load rather than safety. An established customer keeps the table value,
      because history should count for something.
      ⚠️ **Required a correction to 2b:** the periodic refresh would have
      handed +15 back after 90 days to an account that had done nothing,
      making this decorative. `score_refresh_service` now skips any subject
      whose last penalty is newer than their last `CLEAN_ORDER` — recovery
      rewards good behaviour over time, not the passage of time.
- [ ] **Identity is the payment instrument, device and address — not the
      account.** What the incumbents actually dedupe on, because a new email is
      free while a new card, device and flat are not. Worth naming even if not
      built; it shows where the real boundary sits.

Already built, and the honest framing: the residual loss is **bounded** rather
than eliminated — `goodwill_cap_per_window`, Rule A (one refund per order) and
`max_refund_percentage`. Some leakage is a cost of doing business, not a bug.

---

> **Test-suite note, found while building 2d.** The suite is not safely
> runnable in arbitrary subsets. `tests/test_evidence_and_quality.py` does
> `db.query(Order).first()` and assumes a row exists — it passes in a full run
> only because earlier modules create orders, and fails on its own.
> **Pre-existing, not introduced by Phase 2**, but it matters now that targeted
> module runs are the normal workflow. Each module should build what it needs,
> as `test_velocity_and_settings.py` does. Low priority; fold into Phase 5 when
> CI is set up, since CI is where subset runs will actually bite.

---

## Phase 3 — UI/UX pass

**Split into 3a and 3b on 2026-12-04.** The phase was written as cosmetic, but
two of the items under it are functional: features built in Phase 2 that a real
user cannot reach, and an order that could be bricked permanently. Those are
3a, because they change what a demo video can even show — and the video is what
goes in the cold email. Polish is 3b.

### 3a. Reachability ✅ DONE *(2026-12-04)*

Phase 2 built three things and shipped no UI for them. §2c flagged its own gap
("not reachable by a real user until the Phase 3 UI pass adds the three forms")
but **this checklist never picked it up** — the deferral fell through the crack
between the two sections. Recorded so the same thing is not repeated.

- [x] **The human-review action.** `POST /customer/complaints/{id}/request-review`
      existed from 2a with **no caller anywhere in the frontend**, while
      `ComplaintOut` already shipped `human_review_eligible`,
      `human_review_requested` and `grievance_note` under a comment reading
      "the frontend uses it to show the action". §7's whole escalation ladder
      was unreachable. Now on the Past Complaints card, in §7's order — the
      reasoning first, then the route, then the grievance address only if one
      is configured. Gated on the exact statuses `request_human_review`
      accepts, so a `CLOSED` complaint never draws a button the server would
      refuse, and `GOODWILL_RESOLVED` is not missed.
- [x] **Party-facing appeals, all three roles**, at `frontend/src/app/appeals/page.tsx`,
      linked from the customer, restaurant and courier headers. One route
      rather than a copy per portal, mirroring `api/appeals.py` being one
      router "because the rule is identical whoever is appealing". The role
      comes from the API's own `subject_type`, never from the browser. An
      appeal is raised **from a record**, never a blank form, which makes
      `submit_appeal`'s "must name a target" rule structural rather than
      remembered. The confirmed-fault figures are shown to a **restaurant
      only**, as §2c specifies — the endpoint returns them for every subject
      type, so the narrowing is deliberate.
- [x] **Retry resume, and the bricked order behind it.** See the §7 note: an
      unfinished retry blocked its order forever, by two separate paths. Both
      closed. This one was a correctness bug, not a UI gap.
- [x] **Rule 5's prose channel closed.** An admin's free-text adjustment reason
      could carry the score to an appellant through `/appeals/eligible`. Found
      while building the page that first rendered it. See the §8 note.
- [x] **Session token out of `localStorage`.** The JWT was mirrored there and
      read back as a Bearer header, while `get_current_user` already accepts
      the HttpOnly cookie the browser sends anyway — so the copy bought
      nothing and handed the token to any successful XSS, which is what
      HttpOnly exists to prevent. `lib/api.ts` now relies on the cookie alone.
      Also hardened: an empty 204 body no longer makes a successful DELETE
      throw, and a 422 surfaces its first field message instead of a
      `JSON.stringify` of the whole pydantic validation object.
- [x] **Delivery portal unlocked from phone width.** The roadmap recorded it as
      having "zero responsive breakpoints", which is true but reads the wrong
      way round: it is `max-w-md` throughout, so it is mobile-**first** and
      fine on a phone — the defect is that it stays a 448px ribbon on a laptop.
      Now widens to `lg:max-w-5xl` with the order lists as a two-column grid,
      the camera card width-capped, and the phone layout untouched.
      `TimedCamera` and `VerdictReasoning` were also listed there; both are
      already fluid (`aspect-video`, `flex-wrap`, `overflow-x-auto`), so the
      real work in 3b is the `grid-cols-3` photo chain on a narrow screen.

### 3b. Presentation

- [x] **Collapse the description step into the item step — DONE 2026-12-04.**
      The dish and the description are now one screen and one reply, so the
      customer answers **two** prompts before the camera rather than three.
      `AWAITING_DESCRIPTION` is retired (kept in the enum, still accepted by
      the reply handler, so a conversation left mid-flight by the old build
      finishes).
      **Built required, not optional** — a deliberate departure from the plan
      below. The plan's reasoning was investigated and is wrong in a way worth
      recording: the description does **not** steer the detector. See the §3
      note in `COMPLAINT_SYSTEM_DESIGN.md` — `claimed_classes_for` works off the
      selected dish's menu mappings, and the excluded-ingredient verdict works
      off `order_items.exclusions` recorded at checkout, so *"I ordered it
      without lettuce and it was there"* needs no typed text at all. What the
      description actually decides is a **mis-pressed category button**, plus
      the customer's own words in front of a reviewer. Keeping it required also
      leaves the `OTHER` queue loophole (below) exactly where it is today
      rather than widening it.
      Also fixed here: §7's claim that a retry "may correct its description"
      was false — `process_retry_photo` accepted one but no step offered it.
      Text is now accepted at `AWAITING_PHOTO`, appending to the description
      without moving the step. Two new tests; **165 pass**.

- [x] ✅ **The `OTHER` free route to the admin queue — CLOSED 2026-12-04.**
      Decided: route it if the orchestrator can place it in one of the four
      categories, and otherwise decline politely rather than escalate.
      `chat._decline_out_of_scope` ends the conversation with `OUT_OF_SCOPE`
      after **one** clarifying question, naming what can be checked. No
      complaint record, no trust event and no lockout — so a late delivery
      costs the customer nothing and does not close the order. Also fixes the
      Groq-unavailable case, which was the worse half: `fallback_routing` kept
      `OTHER`, making the escalation guaranteed rather than merely possible.
      Pinned by `test_a_complaint_no_model_can_check_is_declined_not_escalated`,
      which asserts no complaint row, no new ledger row, and that the order
      stays open. **166 tests pass.** Original write-up kept below.

- [x] ~~🔴 **The `OTHER` category is a free route to the admin queue.**~~
      Found 2026-12-04 while collapsing the description step. **Pre-existing —
      not introduced by that change**, and not made worse by it, but real.
      `ModelRegistry.get_adapter_for_category` has no mapping for `OTHER`, so
      it raises; `verification_pipeline` catches it and returns `FAILED`; and
      `decision_engine` turns a failed pipeline into `MANUAL_REVIEW` with
      `fault="NONE"` — **no trust penalty**. So a complaint the orchestrator
      cannot route to one of the four categories reaches a person every time,
      repeatably, at zero cost to the claimant. Today the mandatory description
      usually rescues it, because the LLM re-routes `OTHER` to a real category
      — but it cannot when the complaint genuinely fits none of them ("my food
      was cold"), and it cannot at all when Groq is unavailable and
      `fallback_routing` leaves the category as `OTHER`.
      This is in direct tension with §7's "exactly one route to a human", whose
      whole argument is that if bad luck and bad faith both escalate, the queue
      becomes the default path and the automation is decorative.
      **Options, not yet decided:** terminate an unroutable `OTHER` with a
      stated reason, as §7 already does for quality failures and duplicates;
      or drop "Something else" from the options; or accept it and say so
      plainly. Worth settling before the demo, since it is the kind of hole a
      reviewer will go looking for.

- [ ] ~~**Collapse the description step into the item step.**~~ *(done above;
      the original plan text is kept below for the record, including the
      reasoning that turned out to be wrong.)* The flow is
      currently `AWAITING_CATEGORY → AWAITING_ITEM → AWAITING_DESCRIPTION →
      AWAITING_PHOTO` — three turns before a photo. Show an **optional**
      free-text box directly under the item picker instead, and drop
      `AWAITING_DESCRIPTION` from the step machine. Safe because the LLM only
      classifies and phrases: a blank description falls through to the
      deterministic routing that already exists for the no-Groq case, and no
      verdict, refund or score depends on it. Raised 2026-12-03.

      ⚠️ **That safety argument was checked on 2026-12-04 and is half wrong.**
      The half that holds is the important one: `claimed_classes` passed into
      the pipeline comes from `claimed_classes_for()` — the selected item's
      **menu mappings** — not from the LLM's `claimed_ingredients`, which is
      only recorded in `conversation.llm_routing`. So no verdict, refund or
      score does depend on the description. Confirmed, not assumed.
      The half that does not: with `GROQ_API_KEY` set, a blank description does
      **not** reach `fallback_routing`. `route_complaint` is still called with
      "What the customer wrote: (nothing yet)", and the model is free to set
      `needs_followup` — reintroducing the very turn being deleted, except
      nondeterministically. Worse, `chat.py` guards that transition with
      `step == AWAITING_DESCRIPTION`; delete the step and the guard is dead, so
      the follow-up can either never fire or fire repeatedly.
      **Do this instead:** on a blank description skip the LLM call and use
      `fallback_routing` directly — deterministic, matches the intent, saves a
      Groq call. Non-blank calls as today with one follow-up, guard rewritten
      against `AWAITING_FOLLOWUP`. Breaks
      `tests/test_trust_and_assistant.py:246` by design.

- [x] **Responsive fix — DONE 2026-12-05.** `delivery/page.tsx`,
      `TimedCamera.tsx` and `VerdictReasoning.tsx` had **zero** breakpoints,
      and delivery is the phone-first, camera-critical path. All three were
      rebuilt. `VerdictReasoning`'s photo chain was a fixed `grid-cols-3`,
      which squeezed each custody photograph to about 90px on a handset; it is
      one column below `sm` now.

- [x] **The whole front end was redesigned — DONE 2026-12-05.** Not "visual
      polish": a new identity, a new type system and a rebuild of every screen.

      **Identity.** Renamed ClaimWard. Forest `#1F3D2B`, sand beige `#E8DCC4`,
      and an electric purple that is deliberately **not** the one in the
      original swatch: `#8B5CF6` is exactly Tailwind's default violet-500, it
      fails WCAG AA as text on all three of our grounds, and it is one of the
      most recognisable machine-made colours in use. `#6E2BF0` reads the same,
      passes at 6.43:1 on white and 4.73:1 on beige, and is nobody's default.
      Purple means one thing across the whole site: the system has committed
      to a decision. Bricolage Grotesque, Schibsted Grotesk and Martian Mono
      arrive through `next/font`, so they are served from our own origin and
      no visitor's address reaches a third party.

      **New surfaces.** A landing page at `/`, sign-in moved to `/login`, and
      a public model playground at `/demo` backed by `backend/api/demo.py`.

      **Every portal rebuilt**: customer, courier, kitchen, admin console,
      review queue, both appeals pages, the complaint assistant, both cameras,
      the verdict panel and the evidence drawer.

      **Measured, not asserted.** `sloplint` (Hallmark) went from **24 FAIL to
      0** across the front end. The remaining findings are all justified on
      the record: two live `getUserMedia` streams have no `poster` because
      there is no first frame to show; two card-as-button patterns have long
      concatenated labels by design; two "fake send" warnings are false, since
      the lint cannot trace a handler through `apiFetch`.

      **Seven `alert()` calls and two `confirm()` calls are gone**, each
      replaced by something in the page that survives being read. A dialog
      that blocks the tab and discards its message on dismissal is worst
      exactly where these were: a courier outdoors, a kitchen mid-service.

- [x] **Empty, loading and error states everywhere — DONE 2026-12-05.**
      Every list has an empty state that says what would put something in it,
      every fetch has a loading state, and every refusal is shown where the
      action was taken rather than in a dialog.

- [ ] **Record a 2–3 minute demo video.** This is what goes in the cold email,
      not a repo link. Nobody clones 3 GB from a stranger.

---

### 3c. Demonstration access *(added and completed 2026-12-05)*

- [x] **One-click entry to the four portals.** There is no sign-up, because
      there is nothing real to sign up to, so a first-time visitor otherwise
      could read about the system but never see it. The seeded passwords used
      to be hard-coded in the client bundle; the alternative on the table was
      publishing them in the README, which is equally public with more
      friction. Instead `POST /api/auth/demo-login` takes a **role, never an
      address**, so the hole is exactly four accounts wide and nothing in the
      request can widen it. It shares `_issue_session` with the password
      login so the two cannot drift, returns **404** rather than 403 when
      disabled so a prober learns nothing, and fails closed if a demo email is
      ever repointed at an account of another role.

- [x] **A 24-hour refresh.** Anybody can look around, so anybody can also
      leave the system in a state the next visitor lands on: one person
      setting the refund ceiling to zero is enough to make the whole thing
      look broken. `backend/services/demo_refresh.py` wipes the transactional
      state and restores the catalogue; accounts, profiles and restaurant rows
      survive. The table list is **derived from the metadata** rather than
      written out, so a table added later is cleared by default, which for a
      demo reset is the safe direction. Menus come from
      `backend/services/demo_catalog.py`, which the seed imports too, so the
      two cannot drift.

      ⚠️ **Both of these must be switched off wherever data is real.**
      `DEMO_LOGIN_ENABLED` is an authentication bypass; `DEMO_REFRESH_ENABLED`
      destroys data unrecoverably. See the Phase 5 note about running the
      refresh on more than one worker.

---

## Phase 4 — ML track ✅ COMPLETE *(2026-12-05)*

> **Final tally: four models retrained, two swapped.** Spillage (→640) and
> foreign object (→512) replaced. The package verifier was re-verified
> byte-identical and kept. Ingredients was retrained clean — boxes conserved,
> split grouped — and **not** swapped: the head-to-head came out a tie inside
> noise (+0.028 per-class mean, −0.019 box-weighted), and the fallback rule
> fixed in advance keeps the incumbent on a tie. The run's real product was
> finding that the published ingredient figure was measured on an ungrouped
> split. See `MODEL_SELECTION.md` §4 and `PAPER_AUDIT.md` D4.

Spec: `ML_RETRAINING_NOTES.md`. **Outcome: `MODEL_SELECTION.md`** — every metric
for all four models, old vs new, with the reason for each choice. Read that
first; this section is only the audit trail.

**Reordered ahead of hosting on 2026-12-02.** Working documents:
`CLASS_SET_DECISION.md` · `KAGGLE_SETUP.md` · `PAPER_AUDIT.md` ·
`notebooks/0{0,1,2,4}_*.ipynb`.

### What shipped

- [x] **Weights archive policy** — `weights_archive/` holds each replaced
      `best.pt` with the reasoning. Both archives checksum-verified before the
      overwrite.
- [x] **Leakage audit.** Spillage **confirmed leaking**: 63 of 68 test images
      share a source photo with training. Foreign object clean (0/266).
      Ingredients effectively clean (5/1108). Every split since is grouped by
      source photo.
- [x] **Foreign object baselined** — it had no recorded metrics at all despite
      holding the most financial authority.
- [x] **Spillage replaced.** Published 0.98 does not reproduce (0.7401 on its
      own leaky split). New: grouped 5-fold, `spill` mAP@50 **0.9496 ± 0.031**.
      Served at 640.
- [x] **Foreign object replaced** at 512, chosen on **presence recall**
      (0.338/0.587 vs 0.200/0.478) rather than mAP, and 2.15x faster.
- [x] **Package verifier re-verified** — pipeline re-run, `hybrid_config.json`
      reproduced byte-identical. F1 **0.8706**, leave-one-order-out. The
      strongest model in the system.
- [x] **Task-level metrics** replace mAP as the headline: presence recall,
      count-within-tolerance, signed count bias, CPU p50/p95.
- [x] **Paper audited** — `PAPER_AUDIT.md`, **20 issues**, four of them
      disqualifying. Correction is Phase 5b.

### Carried into Phase 5

- [ ] **Ingredients unresolved.** Three retrains failed on a label-handling
      defect, not resolution or class count (`ML_RETRAINING_NOTES` §10).
      `notebooks/04_ingredients_clean.ipynb` is the clean rebuild: v7 only, 31
      menu classes + `other_food` sink, no box or image ever deleted. **Its §8
      head-to-head decides ship-or-fall-back.** If it wins, two frontend strings
      saying `"YOLOv11s, 104 classes"` change with it
      (`app/demo/page.tsx:21`, `components/landing/ModelCards.tsx:36`).
- [ ] **The fraud direction is still unmeasured.** Everything measured so far is
      about catching real problems; nothing measures a *fabricated* claim
      wrongly reaching `APPROVED`, which is what the system is named for.
- [ ] **`conf_high` = 0.65 is badly placed** for the foreign-object model, whose
      confidences rarely reach it. Never tuned against a measured distribution.
- [ ] **Shoot 30 more tamper orders → 40 total.** Still the highest value per
      hour in the project: no GPU, no labelling, refit runs on the Mac in
      5-15 min. Vary backgrounds while shooting (§5.1, §5.2).
- [ ] Class-constrained inference + configurable detector confidence (§1.1,
      §1.2) — no retraining; measure the product impact first.

---

## Phase 5 — Observability → paper → host

**Run in this order.** Observability first because it is the only step that
makes the others debuggable; the paper before hosting because its numbers are
already measured and go stale the moment the models move again; hosting last
because it is the only irreversible step.

Hosting shape, decided but not detailed: **CI/CD + Docker**, platform open.

### Phase 5a — Observability

- [ ] Request IDs + structured logging; trace one complaint end to end
      (pipeline → decision engine → refund → ledger). Currently impossible.
- [ ] LLM metrics: latency, tokens, cost, fallback rate.
- [ ] `/metrics` endpoint + a small admin dashboard.
- [ ] **Move the 24-hour demo refresh onto the platform's scheduler.** It runs
      today as an in-app asyncio loop (`backend/core/demo_scheduler.py`), which
      was the right call while nothing is hosted: it needs no cron and works
      the same on a laptop. Two things change once it is hosted.

      **It must not run on more than one worker.** The loop lives in the
      process, so N workers means N loops. The timestamp in
      `application_settings` makes a double refresh unlikely rather than
      impossible, and two of them racing would interleave deletes. A platform
      scheduler hitting one endpoint, or a single-worker deployment, removes
      the question.

      **It must be off wherever data is real.** `DEMO_REFRESH_ENABLED=false`.
      What it does is not recoverable, and the same applies to
      `DEMO_LOGIN_ENABLED`, which is an authentication bypass for four named
      accounts.
### Phase 5b — Correct the technical paper

`PAPER_AUDIT.md` lists **20 issues** against `Group-35_TechnicalPaper.pdf`, each
with the corrected value and the file it was verified against. Fix in this
order; the first five are the ones that would fail a reviewer who checked.

- [ ] **A1** Ingredient mAP@50 is reported as 74.10%; `training_results/` records
      **43.04%**. None of the four metrics in that table row match. It is the
      headline result and it is repeated in the conclusion.
- [ ] **D1** The paper claims augmentation touched only training data. 63 of 68
      spillage test images share a source photo with training. State the leak and
      report the grouped-split numbers — a paper that finds its own leakage is
      more credible than one that never looked.
- [ ] **C1** Every in-text citation renders as `[?]` — all six. Rebuild and
      confirm none survive.
- [ ] **B1** Abstract says F1 67.72%; body and Table III say 57.72%.
- [ ] **A3/A3b/A4-A7** The package verifier is **understated by 21 F1 points**
      (87.06% actual vs 66.12% claimed), the CV protocol is described as 5-fold
      when it was leave-one-order-out over 10 orders, and global vs patch
      similarity are **ranked backwards** — patch is the strongest feature by
      ~15 AUC points, not the weakest. This section *improves* the paper.
- [ ] **A8** "Ten automated tests" — there are **193** across 19 files.
- [ ] **E1** The supervisor's email address is a student's.
- [ ] Remaining: C2-C4 (uncited and unverifiable references, Siamese
      attribution), D3 (the unsubstantiated 8,000-image figure), F1-F3 (wording).
- [ ] Reframe around **task-level metrics** and **data-scarcity-as-thesis**,
      using `MODEL_SELECTION.md` as the source of numbers.

### Phase 5c — Host *(the only deploy, and the only irreversible step)*

> **Blockers found while finishing Phase 5a, 2026-12-05.** Two were fixed on
> the spot because they are security holes on the path to deploy; the rest are
> listed here because they are deploy-time decisions, not code.

**Fixed already:**

- [x] 🔴 **A session-signing key was committed in `docker-compose.yml`.**
      `SECRET_KEY: foodguard-production-super-secret-key-32chars-minimum-length`
      passed the length check and would have booted. It signs the session JWT,
      which carries `role`, so anyone who read the repository could mint an
      admin token — the same hole as the `.env.example` key already in
      `BLOCKED_SECRET_KEYS`, re-introduced in a different file. Added to the
      blocklist, and both it and `POSTGRES_PASSWORD` now come from the
      environment with `${VAR:?}` so the stack fails fast instead of starting
      on an empty value.
- [x] 🔴 **The production validator did not check the two demo switches.**
      It checked `COOKIE_SECURE` and `CORS_ORIGINS` but not
      `DEMO_LOGIN_ENABLED`, which **defaults to true** and issues a session for
      four named accounts — one an admin — with no password. A production
      deploy would have booted with an authentication bypass. Same for
      `DEMO_REFRESH_ENABLED`, which deletes data irrecoverably. Both now refuse
      to boot when `ENVIRONMENT=production`, and both are still allowed outside
      it, so the demo still works.

**Still open, and all of them configuration rather than code:**

- [ ] **No CI/CD exists.** `.github/workflows/` is absent. The suite is 284
      tests and `next build` is clean, so the pipeline is the easy part: run
      pytest, run `tsc --noEmit`, build both images. This was asked for
      explicitly ("combine ci/cd pipeline with use docker").
- [ ] **Set `METRICS_TOKEN`** or `/metrics` stays disabled — it returns 503
      until one is configured, by design.
- [ ] **Set `WARM_MODELS_AT_STARTUP=true`.** Off by default so the test suite
      does not load ~1 GB; on, it stops the first real complaint paying the
      DINOv2 load, which `ML_RETRAINING_NOTES` 5.4 notes can expire a capture
      token.
- [ ] **Set `GROQ_COST_PER_MTOK_IN/_OUT`** from Groq's live pricing page. Left
      at 0 the telemetry panel reports tokens but no cost, deliberately — the
      published figures could not be confirmed (trackers said $0.075/$0.30,
      Groq's own launch post said $0.10/$0.50).
- [ ] **Single worker, or `PROMETHEUS_MULTIPROC_DIR`.** Two separate reasons
      now converge on this: the in-process demo scheduler (below) and
      per-process Prometheus counters, which make a scrape appear to jump
      backwards between workers.
- [ ] **Set `SENTRY_DSN`** if errors should be reported; unset it is simply off.



- [ ] **Host it.** Managed Postgres + object storage for evidence (the storage
      interface already exists for this). Budget **$10–20/mo** — free tiers will
      not hold 3 YOLO models + DINOv2 (~1 GB resident, ~350 MB first download).
- [ ] Warm the models at startup so the first real complaint does not pay the
      DINOv2 download cost — see `ML_RETRAINING_NOTES.md` §5.4, where that
      latency can unfairly expire a capture token.
- [ ] **Seed a demo account with a pre-walked complaint**, so a visitor sees the
      full flow in 30 seconds without driving an order through the chain.
- [ ] JWT revocation or a shorter expiry. Logout currently only deletes the
      cookie; a captured token stays valid up to 7 days.
- [ ] Verify the Phase 1a config fixes actually hold in the hosted environment.

---


- [ ] **`datetime.utcnow()` is deprecated — 875 warnings in the test run.**
      Scheduled for removal in a future Python; 3.12 only warns, so nothing is
      broken today. The fix is mechanical (`datetime.now(timezone.utc)`) but
      touches every `default=datetime.utcnow` in `backend/models/entities.py`,
      plus `capture_token_service.py` and several tests. Doing it properly means
      timezone-aware columns, which Postgres supports and SQLite does not —
      so it belongs after the Postgres move, and the test-suite comparison
      behaviour needs checking. Not blocking, but it is real future breakage.



## Phase 6 — Resume change & job search *(starts after Phase 5c)*

- [ ] Resume bullets from `PROJECT_REFERENCE.md` — **`[BUILT]` items only.**
- [ ] GitHub profile README linking the live demo.
- [ ] Short architecture write-up (LinkedIn or blog) — this is what gets
      forwarded internally.
- [ ] **Cold emails, framed around AI-generated refund fraud.** Zomato's CEO
      publicly flagged fake AI insects and smashed cakes as a live problem and
      said safeguards are being *scaled*, not solved. The structural weakness is
      that a complaint photo is judged in isolation — and the three-photo chain
      means yours never is. Lead with that, not with ingredient detection.

---

## Open decisions

| # | Decision | Needed by |
|---|---|---|
| 1 | Score refresh: **decay toward 100** (recommended) or hard reset? | Phase 2b |
| 2 | Appeals against **a decision/penalty event** (recommended, preserves §8 rule 5) or against the score itself? | Phase 2c |
| 3 | Cross-order complaint velocity cap, or is three strikes via the ledger deliberate? | Phase 2a |

---

## Fixed in passing

- [x] **Every rate-limited endpoint must declare `response: Response` — fixed
      2026-12-04.** `/customer/chat/{id}/reply` returned **500 on every call
      whenever rate limiting was enabled**, which is any real server, since
      `FOODGUARD_RATELIMIT_ENABLED` defaults to true. The limiter runs with
      `headers_enabled`, so slowapi appends `X-RateLimit-*` to *every* response
      and raises `parameter 'response' must be an instance of
      starlette.responses.Response` when the endpoint takes no such parameter.
      Broken since `73d1ae0` (Phase 1c) — the signature never had one.
      **Why nothing caught it for three phases**, which is the more useful
      lesson: `tests/conftest.py` switches limits off for the whole suite, so
      `_inject_headers` short-circuits on `self.enabled` and never runs; and
      `tests/test_rate_limiting.py`, the one module that turns them back on,
      only ever called `/auth/login` — which happens to declare
      `response: Response` because it sets the session cookie, and therefore
      worked by luck. The control was tested on the one endpoint where the bug
      could not appear.
      `test_the_chat_reply_works_with_limits_on` now drives the chat with
      limits on and asserts the headers as well as the 200 — the headers
      matter, because a status-only assertion would still pass if somebody
      "fixed" it by disabling `headers_enabled`, which would leave a throttled
      client with no idea when to retry. Verified by reverting the fix and
      watching it fail. **167 tests pass.**

---

*Cross-references: `PROJECT_REFERENCE.md` (master reference, BUILT/PLANNED
status) · `ML_RETRAINING_NOTES.md` (ML spec, 13 catalogued bugs) ·
`COMPLAINT_SYSTEM_DESIGN.md` (design record — §7 escalation, §8 trust, §9
settings, §10 UI, §16 risks).*
