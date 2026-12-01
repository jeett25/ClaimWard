# FoodGuard — Execution Roadmap

**Working branch: `v2`.** `main` stays at `ca2caa4` as the revert point. All
phase work lands on `v2` or branches off it.

Phases 1–4 are sequential. Phase 5 (ML) runs in parallel once Phase 1 is done.
Phase 6 starts after Phase 4 — **apply for jobs with a hosted demo and honest
0.43 mAP, not an unhosted repo with 0.55.**

Status: `[ ]` not started · `[~]` in progress · `[x]` done

---

## Phase 0 — Protect the irreplaceable data ⚠️ DO THIS FIRST

Nothing else in this roadmap matters if this is lost. Roughly one hour of work.

- [ ] **Back up `data/siamese/` to two places, at least one off-machine**
      (external drive + cloud bucket). 889 MB, 120 hand-shot photographs across
      10 orders. **No public dataset of this kind exists and nothing in the repo
      can regenerate it.** It is gitignored for size, so **git is not backing it
      up** — it currently exists on one Mac. Everything in
      `backend/siamese/data/` is derived from it, so losing the images means the
      tamper verifier can never be refit, re-tuned or extended again.
- [ ] **Store `ROBOFLOW_API_KEY` outside this repository** (password manager).
      Without it, none of the labelled datasets are re-downloadable and
      re-labelling 1,896 images by hand is the only alternative.
- [ ] **Verify all three Roboflow projects actually export** —
      `fraud-v2-gcy48` v6, `spill-mcspt` v3, `insect-kuend` v1. Access was
      confirmed, but confirm the *downloads* before Phase 5 depends on them.
- [ ] Optional: also back up `data/ingredients_merged/{valid,test}` once
      regenerated — the test split is what makes the published numbers
      reproducible.

See `PROJECT_REFERENCE.md` §10 for the full recoverability table.

---

## Phase 1 — Correctness & deployment safety

Everything here is either a live bug or a prerequisite for hosting.

### 1a. Deployment safety config *(do first — small, self-contained)*

- [ ] **`SECRET_KEY` fail-fast — and reject the known default, not just an empty
      value.** `backend/core/config.py:20` has a hardcoded fallback committed to
      a public repo. Deploy without setting it and anyone who reads the GitHub
      repo can forge a session JWT for any user, including admin.
- [ ] **Rotate the key and stop shipping it.** The *same* string currently
      appears in three places: the `config.py` fallback, the committed
      `.env.example`, **and the working `.env`** (because the example was
      copied, exactly as `docs/SETUP.md` line 59 suggests). A presence check
      alone is therefore not enough — anyone following the setup docs would pass
      it while still running the public key. Generate a fresh key, update the
      local `.env`, replace the value in `.env.example` with a placeholder, and
      change the SETUP.md wording from "the example value works" to an
      instruction to generate one.
      *(Harmless today — nothing is hosted — but it must be fixed before
      Phase 4, and the fail-fast must blocklist the old string so a stale
      deployment cannot boot with it.)*
- [ ] **`COOKIE_SECURE` from environment.** `backend/api/auth.py:46` hardcodes
      `secure=False`; the comment admits it should flip in production but
      nothing enforces it.
- [ ] **`CORS_ORIGINS` from environment.** `backend/main.py:31` hardcodes
      `localhost:3000`, so the frontend breaks against a hosted backend.
- [ ] Fix `delete_cookie` to mirror the `samesite`/`secure` attributes used on
      `set_cookie`, or the cookie may not clear in some browsers.

### 1b. Database

- [ ] **SQLite out of production.** Drop the default in `config.py`, delete
      `foodguard.db`, update `README.md` and `docs/SETUP.md` (Option C).
      **Keep SQLite in `tests/conftest.py`** — it is why 81 tests run in 25s
      with no database server, and it will run in CI without one. The position
      to state is "Postgres in production, SQLite in tests, deliberately."
- [ ] **Alembic, and remove `Base.metadata.create_all`** — ⚠️ **one atomic
      change.** `backend/main.py:18` creates tables at import time. Leave it in
      while adding migrations and tables get created outside migration control,
      desyncing Alembic's version table from reality. Verify
      `tests/conftest.py` still builds its throwaway schema afterwards.
- [ ] Follow-up: the money and concurrency tests should eventually run against
      Postgres in CI, since SQLite exercises neither `NUMERIC(10,2)` precision
      nor real row locking — the two reasons for switching. Not blocking.

### 1c. Product-logic bugs

- [ ] **Whole-order refund bug.** `decision_engine._spillage()` and
      `_foreign_object()` both return `_money(order_total)`. One spilled dish in
      a ₹2,000 six-item order refunds everything, including the delivery fee and
      five untouched dishes — while the missing-item path is carefully
      proportional. Make both line-proportional. **Largest financial
      inconsistency in the system.**
- [ ] **Record `fault_party` on `refund_transactions`.** Fault attribution is
      the most valuable output of the whole evidence chain and is currently
      discarded after the decision. A real platform debits the courier's
      settlement rather than the restaurant's.
- [ ] **Rate-limit `/auth/login` and the chat endpoint.** The chat endpoint also
      spends Groq credits, so it is a cost vector as well as an abuse one.
- [ ] **Groq call resilience.** `llm_orchestrator._request` runs synchronously
      inside the request with a 20s timeout and no circuit breaker. The
      deterministic fallback handles a *failed* call correctly, but a
      slow-but-alive Groq blocks a worker thread for up to 20s per complaint.
      Add a short-circuit after repeated failures so the fallback engages
      immediately instead of every request paying the timeout.

---

## Phase 2 — Human-in-the-loop & trust governance

Two related things: letting a dissatisfied customer reach a person, and letting
any party contest their trust score.

### 2a. Complaint escalation

- [ ] **"Request human review" action**, unlocked **only** after 2 rejections in
      the same conversation, or on `MANUAL_REVIEW` (a model failure is our
      fault, not theirs). Keeps design-doc §7's rule — no human button on first
      contact, because offering one makes it the first thing everyone presses.
- [ ] **Admin review screen:** full transcript, every photo attempt, each
      model's raw output, and all three parties' trust scores.
- [ ] Approve / reject / override with a mandatory reason → `AdminAuditLog`.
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

### 2b. Periodic score refresh

Decided: scores recover over time, on an admin-configurable period (target
2–3 months).

- [ ] New admin settings: **refresh interval** (default ~90 days) and **recovery
      amount per interval**. Both live, no redeploy — consistent with §9.
- [ ] A scheduled job applies the refresh and writes a **`PERIODIC_REFRESH`
      ledger row per subject**, so the append-only `fraud_events` history stays
      complete and every score remains explainable by the rows behind it.
- [ ] **Never auto-refresh a subject with an open escalation or dispute.**
- [ ] The admin's **confirmed-fault rate per 100 orders** must be computed from
      the full ledger and **not** reset by a refresh, so a refresh never blinds
      a reviewer to real history.

> ⚠️ **Design flag — decay, do not reset.** A refresh that returns everyone to
> 100 makes the ledger gameable: commit fraud, wait 3 months, repeat. The
> `fraud_events` history survives, but the *derived score* is what actually
> gates decisions, so a hard reset is functionally amnesia.
>
> **Recommendation:** move each score a configurable amount *toward* 100 per
> interval (e.g. +15, clamped at 100) rather than setting it to 100. A customer
> at 46 recovers to 61 → 76 → 91 over three periods, which is genuine
> rehabilitation, while a repeat offender never outruns fresh penalties. Same
> intent, not exploitable. **Your call — the setting can express either.**

### 2c. Score appeals — all three parties

Decided: customers, restaurants and delivery partners may all appeal to the
admin with a reason; the admin may adjust. This also resolves the
"restaurants have no route to contest" gap.

- [ ] New `score_appeals` table: subject, reason, optional supporting detail,
      status, admin decision, decided-by, timestamps.
- [ ] Appeal submission for all three roles.
- [ ] Admin queue showing the appeal beside that subject's ledger history and
      fault rate.
- [ ] Admin decision reuses the **existing** `MANUAL_ADJUSTMENT` event in
      `fraud_score_service` (already built, with a mandatory reason) plus an
      `AdminAuditLog` entry. No new score-mutation path — §8 rule 4 says only
      the rules engine and admin adjustment may move a score.
- [ ] **Rate-limit appeals**: one open appeal per subject, plus a cooldown after
      a rejected one. Without this, appeals become the default path — the same
      reasoning as §7's no-human-button rule.

> ⚠️ **Design flag — you cannot appeal a number you are not allowed to see.**
> §8 rule 5 says scores are **admin-visible only**, because a visible score is a
> gameable one. An appeal mechanism appears to contradict that.
>
> **Recommendation: appeals are against a *decision or a penalty event*, not
> against "my score."** A customer appeals "this complaint was wrongly
> rejected"; a restaurant appeals "this confirmed fault was not ours"; a courier
> appeals "this tamper flag was wrong." The admin sees the score and adjusts it;
> the appellant never learns the number. Restaurants can additionally be shown
> their **confirmed-fault count** — factual, already computed, and the thing
> they would actually dispute — without exposing the score itself.
>
> This keeps §8 rule 5 intact and still gives every party a real route.
> **Settle this before building 2c**, because it determines the UI and whether
> §8 needs amending.

---

## Phase 3 — UI/UX pass

- [ ] **Responsive fix.** `frontend/src/app/delivery/page.tsx`,
      `TimedCamera.tsx` and `VerdictReasoning.tsx` have **zero** responsive
      breakpoints, and delivery is the phone-first, camera-critical path.
      Directly contradicts design-doc §10.
- [ ] Visual polish across all four portals, consistent with the olive/cream
      palette.
- [ ] Empty, loading and error states everywhere.
- [ ] **Record a 2–3 minute demo video.** This is what goes in the cold email —
      not a repo link. Nobody clones 3 GB from a stranger.

---

## Phase 4 — Observability, then host

- [ ] Request IDs + structured logging; trace one complaint end to end
      (pipeline → decision engine → refund → ledger). Currently impossible.
- [ ] LLM metrics: latency, tokens, cost, fallback rate.
- [ ] `/metrics` endpoint + a small admin dashboard.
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

## Phase 5 — ML track *(parallel from Phase 1; spec: `ML_RETRAINING_NOTES.md`)*

Do not reorder these — the leakage audit gates everything measurable.

- [ ] **Weights archive policy in place** before any retraining (notes §0).
- [ ] Restore all three datasets from Roboflow; foreign-object first (§4.2).
- [ ] 🔴 **Leakage audit (§3.1).** Spillage leakage is **confirmed** — the
      foreign-object `prepare_dataset.py` docstring diagnoses it by name, and
      the fix already exists there to port. The **ingredients** pipeline shares
      the same export source and is **unaudited**, so mAP 0.43 may also be
      optimistic. Every other metric is provisional until this is settled, and
      retraining on a leaking split produces a number comparable to nothing.
- [ ] Baseline the **foreign-object** model — it has no recorded metrics at all,
      despite having the most financial authority (§4.1).
- [ ] Class-constrained inference + configurable detector confidence (§1.1,
      §1.2) — **no retraining**; measure the product impact first.
- [ ] Task-level metrics (§2.1): presence recall, count-within-tolerance,
      end-to-end decision accuracy. Replaces mAP as the headline.
- [ ] Class reduction 104 → ~25 by **product relevance**, rebuild the test
      split, retrain on Kaggle (§2.2, §2.3). ⚠️ Blast radius outside ML — see
      notes §6.
- [ ] **Shoot 30 more tamper orders → 40 total.** Highest value per hour in the
      project: no GPU, no labelling, refit runs on the Mac in 5–15 min. Vary
      backgrounds while shooting (§5.1, §5.2).
- [ ] Update the paper: task-level metrics plus **data-scarcity-as-thesis**
      framing.

---

## Phase 6 — Job search *(starts after Phase 4)*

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

*Cross-references: `PROJECT_REFERENCE.md` (master reference, BUILT/PLANNED
status) · `ML_RETRAINING_NOTES.md` (ML spec, 13 catalogued bugs) ·
`COMPLAINT_SYSTEM_DESIGN.md` (design record — §7 escalation, §8 trust, §9
settings, §10 UI, §16 risks).*
