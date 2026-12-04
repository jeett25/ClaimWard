# FoodGuard — Master Project Reference

**Purpose of this file.** One place that explains what this project is, how it
works, what was decided and why, and which numbers are real. Written to be fed
to an LLM later to generate resume bullets, interview answers or a paper
abstract — and to be re-read by me before an interview.

**Status discipline.** Everything below is tagged:
`[BUILT]` verified in code · `[PARTIAL]` exists but incomplete ·
`[PLANNED]` not built yet. **Never turn a `[PLANNED]` item into a resume
bullet.**

Last verified against the code: **2026-12-01**.

---

## 1. One-paragraph summary

FoodGuard is an end-to-end food delivery platform whose real subject is
**automated complaint adjudication under weak evidence**. When a customer
reports a problem with a delivered order, a conversational agent interviews
them, a server-enforced timed camera capture collects evidence, four computer
vision models examine it against a three-photograph chain of custody, and a
fully deterministic decision engine decides the outcome and the refund. The
central design constraint is that **the AI is architecturally forbidden from
deciding anything that moves money** — because the detectors are not accurate
enough to be trusted with that, and the project measures and admits it.

---

## 2. The problem it solves

Food delivery refund fraud is a real and expensive problem, and both failure
directions are costly:

- Refund a false claim → the platform pays for food that was fine.
- Reject a true claim → a wronged customer is called a liar by a machine.

Existing platforms resolve this with human agents at enormous cost, or with
blanket auto-refund policies that invite abuse. FoodGuard's question is: **how
much of this can be adjudicated automatically, and — more importantly — how do
you build a system that is trustworthy when your models are not?**

---

## 3. How it works

### 3.1 The evidence chain `[BUILT]`

Three photographs bind every order. This is the core mechanism and the most
novel part of the project.

```
dispatch ──[comparison A]── delivery ──[comparison B]── complaint
(restaurant)                (courier)                  (customer)
```

| # | Stage | Taken by | Enforced before |
|---|-------|----------|-----------------|
| 1 | Dispatch | Restaurant | `READY_FOR_DISPATCH` |
| 2 | Delivery | Delivery partner | `DELIVERED` |
| 3 | Complaint | Customer | the complaint is created |

**Why this matters:** a single complaint photo can prove almost nothing. But a
complaint photo weighed against two photographs taken by **two other people at
two earlier times that the customer never had access to** can locate *where* in
the chain something went wrong. That is the insight the whole project rests on.

**Stage attribution** `[BUILT]` — `backend/services/verification_pipeline.py`:

| A (dispatch→delivery) | B (delivery→complaint) | Conclusion | Fault |
|---|---|---|---|
| changed | — | tampered in transit | courier, refund |
| same | changed | changed after handover | customer, reject |
| same | same | no tampering | customer, reject |

The package chain runs **first, on every complaint**, whatever the customer
reported. Tampering is not something a customer can reasonably know — someone
reporting a missing sweet has no idea whether the bag was opened en route. So
the detector says *what* went wrong and the chain says *where*.

### 3.2 The four models `[BUILT]`

| Model | Architecture | Job | Classes |
|---|---|---|---|
| Ingredients | YOLOv11s @768px | missing / wrong / short items | 104 |
| Spillage | YOLOv11s | spill vs neat | 2 |
| Foreign object | YOLOv11s | insect / foreign object / safe | 3 |
| Package verifier | DINOv2 ViT-B/14 @448px + logistic head | tamper comparison | binary |

The package verifier is **not** a trained siamese network — it extracts frozen
DINOv2 global and patch features, derives three similarity features
(`global_similarity`, `patch_similarity`, `patch_worst` over the worst 10% of
patches), and fits a logistic regression. Config:
`backend/siamese/data/hybrid_config.json`.

### 3.3 The conversational layer `[BUILT]`

Groq (`openai/gpt-oss-20b`), JSON-schema constrained, in
`backend/services/llm_orchestrator.py`.

**What it is allowed to do:** classify the complaint into one of four model
categories; map the customer's words onto ingredient classes that already exist
in that order; decide whether one essential detail is missing; phrase a
decision already made.

**What it cannot do, architecturally:** approve, reject, set an amount, or move
a trust score. `decision_engine.py` and `refund_service.py` never read anything
it returns.

**Three layers of defence:**
1. JSON schema mode constrains the shape.
2. Everything returned is re-validated in code — ingredient names filtered
   against that order's allowed list, category checked against the enum.
3. A regex rejects any reply mentioning refund/approval/compensation and
   substitutes a neutral line. The outcome is not the assistant's to announce.

**Graceful degradation:** no key, a failed call or a rate limit falls back to a
deterministic path. The buttons already captured the category and the picker
already captured the dish, so the flow completes without the LLM. A demo never
dies on an API hiccup.

### 3.4 The decision engine `[BUILT]`

`backend/services/decision_engine.py` — entirely deterministic, no model
confidence feeds the arithmetic beyond fixed thresholds read from admin
settings.

**The absence rule — the most important design decision in the project.**

> A vision model cannot prove absence. At mAP@50 0.43, failing to detect cheese
> is not evidence the cheese was missing.

Therefore the detector may only ever **support** a claim it can positively
verify, never **reject** one by failing to see something. If nothing from the
dish is detected, the result is `INCONCLUSIVE` and a clearer photo is
requested — it does not become a rejection, and it does not burn a retry.

**Counting tolerance:** a shortfall is only a discrepancy once it exceeds 15%
of the expected count, purely proportional with no floor. The detector merges
overlapping objects and misses occluded ones, so an honest plate of 8 is
routinely detected as 7. Without this the system pays out on detector error.

**Proportional refunds:** `price × missing / expected`. Two missing of eight on
a ₹200 dish refunds ₹50, not ₹200.

**The one claim that rests on positive evidence:** if a customer ordered
*without* spring onion and the detector **finds** spring onion, that is a
positive detection — no trust score, no goodwill path, no human needed. It is
the most reliable verdict the system can produce and the only one that does not
depend on the absence rule.

### 3.5 Trust / fraud scoring `[BUILT]`

`backend/services/fraud_score_service.py`. Append-only ledger (`fraud_events`);
the score on each profile is a cache derived from it.

- Every party starts at 100, clamped 0–100.
- Bands: Trusted 75–100 · Watch 50–74 · High Risk 0–49.
- **Every complaint writes one row per party** whatever the outcome, including
  zero deltas, so a score can always be explained by the rows behind it.
- Deltas come from a fixed matrix only — no model confidence, no LLM output.
- Admin-visible only. Nobody sees their own score, so there is nothing to game.

**Asymmetric weights, with the arithmetic deliberate:** customers accumulate
few events, so −18 per disproved claim runs 100 → 82 → 64 → 46 — the third
strike reaches Watch, the fourth High Risk. Restaurants handle hundreds of
orders, so their penalties are small (−1.5) and recovery is volume-proportional
(+0.1 per clean order). The admin additionally sees a **confirmed-fault rate
per 100 orders**, which is volume-independent and the honest way to compare a
50-order kitchen with a 500-order one.

**Trust never gates clear evidence.** A confirmed insect, spill or in-transit
tamper is positive evidence and is paid out whatever the claimant's score —
otherwise a low score becomes a licence to serve that customer contaminated
food. Trust only decides cases where the models proved nothing either way.

### 3.6 Refund invariants `[BUILT]`

`backend/services/refund_service.py`. Five rules:

- **A** — one full refund per order, then monetary refunds are blocked.
- **B** — cumulative refunds never exceed the order's refundable amount.
- **C** — enforced by an **atomic conditional update**, not by read-then-write:
  `UPDATE orders SET refunded = refunded + :amt WHERE refunded + :amt <= refundable AND refunded < refundable`.
  Correct under concurrency on both Postgres and SQLite.
- **D** — admin overrides cannot bypass the ceiling.
- **E** — an immutable ledger with idempotency-key deduplication.

Honest note worth keeping: `with_for_update()` is a silent no-op on SQLite, so
the old "transactional row locking" claim was untrue of what ran. The invariant
never depended on it — the atomic conditional `UPDATE` is what enforces it, and
that is correct on both engines.

### 3.7 Evidence integrity `[BUILT]`

| Control | What it does | What it honestly does **not** do |
|---|---|---|
| Server-side capture token | single-use, bound to the attempt, expires with the capture window | — |
| SHA-256 duplicate detection | refuses a byte-identical photo used anywhere before | catches reuse, **not** authenticity; a re-saved or re-cropped copy passes |
| Scene-consistency floor | rejects a photo of an unrelated object on package claims | — |
| Quality gate | four OpenCV checks (blur, darkness, over-exposure, resolution) before any model runs | — |
| Live camera only | blocks gallery upload in the UI | **operational control, not a security boundary** — a client that lies about its capture source is not caught; the capture token is the boundary |

**The timer is enforced server-side** by the capture token, not by the browser
countdown. A JavaScript timer is not a security control.

**Screen re-photography is explicitly not solved.** Moiré detection was
considered and rejected (weak on high-DPI screens, and it false-positives on
patterned fabric — including the bedsheet the package dataset was shot on). The
defensible position is architectural: **no single photo decides anything.**

### 3.8 Quality gate `[BUILT]`

Four cheap OpenCV checks run **before a complaint record is even created**, so
a refused photograph writes nothing and scores nobody. A quality failure is a
problem with the *evidence*, not a verdict on the *claim*: the customer gets a
specific reason ("too dark to analyse"), a fresh capture window, and no
penalty. Capped at 3 failures, then the complaint closes with no human and no
penalty, and they may start again.

This is also the answer to "what if your model just fails?" — a model is never
run on an image it cannot read.

### 3.9 Performance engineering `[BUILT]`

DINOv2 at 448px is the slowest step, and the two-comparison chain needs four
encodings. Dispatch and delivery embeddings are therefore **computed at upload
time** — those photos exist hours before any complaint and nobody is waiting on
that request. Complaint-time work drops from four encodings to one.

Embeddings are stored as **float16 `.pt` files beside the photo**, path only in
the database. At ~3 MB per image in float32, storing them in the database would
be ~600 MB per 100 orders.

---

## 4. Tech stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 14 (App Router), TypeScript strict, Tailwind CSS |
| Model console | `/demo` in the Next.js app (replaced a Streamlit app on 2026-12-04) |
| Backend | Python 3.11, FastAPI, Pydantic, SQLAlchemy 2.0 |
| Auth | Argon2id via Passlib, HttpOnly session cookies |
| Database | PostgreSQL (`NUMERIC(10,2)` for money) |
| CV | PyTorch, Ultralytics YOLOv11, DINOv2 ViT-B/14, OpenCV |
| LLM | Groq (`openai/gpt-oss-20b`), JSON-schema constrained |
| Deploy | Docker + docker-compose |

**Scale:** ~21,000 lines across backend, frontend and tests · 25 database
tables · ~50 API endpoints · 4 role-based portals · 81 automated tests.

---

## 5. Results — the real numbers

### 5.1 Ingredients detector

| metric | value |
|---|---|
| mAP@50 | **0.4304** |
| mAP@50-95 | **0.3228** |
| precision | 0.4960 |
| recall | 0.4364 |

Trained 106 epochs (early-stopped), YOLOv11s @768px, 104 classes, ~8,800
images (1,896 hand-labelled via Roboflow + ~6,900 imported from FoodSeg103).

**Context that matters when quoting this:**
- Macro-averaged over all 104 classes, which understates it — **24 classes have
  fewer than 10 test instances**, where one hit or miss swings that class's AP
  by tens of points.
- Restricted to classes with 100+ test instances, mAP@50-95 is **0.408**.
- The dishes the product actually cares about score far higher:
  **noodles 0.90, Sambhar 0.79, vada sambhar 0.78, Medu Vada 0.72**.
- By origin: hand-labelled Roboflow classes **0.345**, imported FoodSeg103
  classes **0.301** — the imported data bought coverage at the cost of quality.
- A 20-epoch mosaic-free fine-tune scored **worse** (0.3142), so the original
  weights are the deployed ones. Recorded rather than buried.

> **Known evaluation gap `[PLANNED]`.** mAP@50-95 is not the operative metric
> for this system. The decision engine consumes a **multiset of class counts
> with a 15% tolerance**, not bounding boxes, so IoU accuracy above ~0.5 is
> irrelevant to product behaviour. The metrics that predict it — per-class
> presence recall, count-within-tolerance accuracy, and end-to-end
> decision accuracy on labelled scenarios — are not yet measured. Until they
> are, quote mAP **with** the context above and say plainly that the
> task-level metric is the one being built.

### 5.2 Spillage detector

mAP@50 ≈ **0.98**, 2 classes, 680 images stratified 544/68/68.

> 🔴 **DO NOT QUOTE THIS NUMBER.** Split leakage is **confirmed**: the Roboflow
> export contains augmented copies of each source photo, and
> `spillage_detect/dataset_tools/prepare_dataset.py` re-splits by filename
> rather than by source photo — so variants of one photograph land in both train
> and test, and 0.98 very likely measures memorisation. The bug is diagnosed in
> the codebase itself (the foreign-object `prepare_dataset.py` docstring names
> spillage explicitly), and the correct grouping logic already exists there to
> be ported. Expect a materially lower honest figure. `ML_RETRAINING_NOTES.md`
> §3.1.
>
> **The ingredients figures above carry the same unverified risk** — same export
> source, grouping behaviour not yet audited.

### 5.3 Package tamper verifier

Leave-one-**order**-out cross-validation — the correct protocol here, because
splitting by *pair* would leak the same package between train and test.

| metric | value |
|---|---|
| AUC | **0.826** |
| changed-recall | **0.848** |
| same-recall | 0.750 |
| balanced accuracy | 0.799 |
| changed-precision | 0.895 |
| orders / pairs | **10 / 350** |

Threshold fitted to hold changed-recall ≥ 0.80 — deliberately biased toward
catching tampering, because a missed tamper wrongs a customer while a false
alarm only costs a review.

> **The honest limitation:** 10 orders is a small sample, and this is the
> project's most novel component. The methodology is sound; the sample is not
> yet persuasive. 120 photographs were taken by hand (10 orders × ~12 angles,
> food packed into bags and photographed sealed and tampered) because **no
> public dataset of this kind exists**. More orders is worth more than any
> parameter change.

### 5.4 Test suite

**81 automated tests** `[BUILT]`, written as behavioural specifications rather
than coverage filler. Representative names:

- `test_an_unreadable_photo_never_becomes_a_rejection`
- `test_a_high_risk_customer_is_still_paid_on_clear_evidence`
- `test_restaurant_penalties_are_small_enough_to_absorb`
- `test_a_reply_that_promises_an_outcome_is_replaced`
- `test_capture_token_is_single_use_and_expires`
- `test_4_concurrent_refund_race_safety`
- `test_a_single_ingredient_dish_can_still_be_judged_missing`

---

## 6. Engineering decisions worth explaining out loud

These are the interview answers. Each is a decision with a reason and a
trade-off, which is what distinguishes this project from a model demo.

1. **The LLM has no financial authority — architecturally, not by prompting.**
   A prompt is a request, not a guarantee. So no code path that moves money
   reads LLM output. Consequence: prompt injection in a complaint description
   changes the wording of a chat reply and nothing else.

2. **A vision model cannot prove absence.** At mAP 0.43, "I didn't detect the
   cheese" is not "the cheese was missing". Policy is built around the measured
   limitation instead of pretending it away.

3. **Counting tolerance has no floor — and that fix mattered.** The rule
   originally read "15%, minimum 1". That floor silently destroyed the
   commonest genuine complaint there is: three burgers ordered and two
   delivered satisfied `2 >= 3 - 1`, so the finding came back
   `VERIFIED_PRESENT` and the system told the customer their photo *showed* the
   burger they never got. The floor only ever mattered on crowded plates, where
   15% already exceeds 1 anyway — so removing it cost nothing and restored the
   short-delivery case.

4. **Tampering is checked on every complaint, not offered as an option.**
   Customers cannot know whether their bag was opened en route, so asking them
   is the wrong question. The detector says what; the chain says where.

5. **A short count never auto-approves.** A customer can simply photograph
   fewer items than they received. So a shortfall chains into the package
   check, and only a package that actually changed makes it credible.

6. **Exactly one route to a human, deliberately.** If unusable evidence, bad
   faith and bad luck all escalate, the admin queue becomes the default path
   and the automation is decorative. Quality failures, duplicates, scene
   mismatches and expired timers all terminate without a person. Two rejections
   on the same complaint is the appeal route — self-limiting, because a
   customer only reaches it by being rejected twice.

7. **Reasoning is never withheld; visual evidence is gated.** Plain-language
   reasons always ("we expected 8 × gulab jamun and found 6") because a
   decision a customer cannot understand is indistinguishable from an arbitrary
   one. Annotated detection boxes only when `visual_evidence_enabled` — handing
   a claimant a map of what the detector keys on tells them exactly what to
   game. One builder produces both layers, so what the reviewer sees and what
   the customer was told cannot drift apart.

8. **Postgres over SQLite, for a specific reason.** SQLite has no native
   DECIMAL and round-trips money through float — unacceptable in a system whose
   central claim is strict financial invariants. Also, a write transaction held
   across several seconds of inference locks the *whole database* on SQLite, so
   a courier action in another tab fails with "database is locked".

9. **Admin settings are live, not constants.** Thresholds, trust bands, the
   capture window, fraud weights and tolerances are database rows editable
   without a redeploy. The decision engine used to hardcode 0.35/0.65 while the
   `application_settings` rows sat unread.

10. **Derived files authorise against their source.** An annotated detection
    image has no database row, so the storage route authorises it against the
    photograph it came from — otherwise every explanation panel shows a broken
    image.

---

## 7. Known limitations — state these before you are asked

1. **No ground truth for order contents.** The dispatch photo is of a *sealed
   package*, so no model can see what was inside. A second "food before
   packing" photo was considered and rejected: restaurants are busy and will
   not photograph twice. This is why the unverifiable-claim path and the trust
   ledger exist at all.
2. **Ingredients mAP@50 0.43.** Mitigated by the absence rule, and the
   evaluation metric itself is the wrong one (§5.1).
3. **Tamper verifier validated on 10 orders.** Sound method, small sample.
4. **Photo authenticity is not proven.** Live capture, capture tokens and
   duplicate detection raise the cost of faking evidence; they do not establish
   provenance.
5. **The dispatch photo is bound to the order row, not its contents.** A
   restaurant could photograph a different package.
6. **Strict termination can trap honest users.** Closing complaints without a
   human stops the admin queue becoming the default path; the cost is that a
   genuine customer with a bad camera can be closed out. Mitigated by generous
   quality thresholds and by letting them start again immediately.
7. **Data scarcity is the binding constraint, not model architecture.** No
   public dataset exists for sealed-package tamper pairs or for dish-level
   ingredient annotation at the granularity this needs. Every dataset here was
   either hand-labelled, hand-photographed, or merged from a badly-labelled
   public set to buy coverage.

---

## 8. What is NOT built yet — do not claim these

| Item | Status |
|---|---|
| Task-level / decision-level evaluation metrics | `[PLANNED]` |
| LLM routing accuracy measured on a held-out set | `[PLANNED]` |
| Observability — tracing, latency, token cost, structured logs | `[PLANNED]` |
| Customer-initiated human escalation after two rejections | `[PARTIAL]` — `ESCALATED` status and admin transcript view exist; no customer-facing request action |
| Live hosted deployment | `[PLANNED]` |
| Database migrations (Alembic) | `[PLANNED]` — schema changes currently require a reseed |
| Object storage backend (S3/R2) for evidence | `[PLANNED]` — interface exists, local disk only |
| Spillage split-leakage verification | `[PLANNED]` |
| Mobile responsive pass on the delivery portal | `[PLANNED]` — 0 breakpoints currently |

---

## 9. Framing guidance for a resume or interview

**Lead with the architecture argument, not the models.** Opening with "I
trained four computer vision models" invites a conversation about mAP 0.43 that
is hard to win. Opening with *"I built a fraud adjudication system where the AI
is deliberately not permitted to decide anything that moves money, because I
measured my detectors and they are not good enough to trust"* leads to a
conversation where every weakness is a design choice already accounted for.

**The differentiator is judgment under constraint, not model performance.** The
honest thesis of this project is: *how do you build a trustworthy automated
adjudication system when your detectors are weak and your data is scarce?* The
absence rule, the package chain, the trust ledger and the single human route
are all answers to that question. That reframe turns the biggest weakness into
the contribution.

**Strongest single talking points, ranked:**
1. Prompt injection cannot move money — and why that is architecture, not a
   prompt.
2. A vision model cannot prove absence, and what that forces the policy to be.
3. The three-photo chain locating *where* in the delivery chain a fault
   occurred.
4. The "minimum 1" tolerance bug that silently broke the most common genuine
   complaint.
5. Exactly one route to a human, and why more routes make automation
   decorative.

---

## 10. Datasets, recoverability and the one thing that cannot be replaced

Large datasets are **not** in the repository. `data/*/data.yaml` records the
exact Roboflow workspace, project and version for each labelled set, so the
annotations are recoverable from immutable Roboflow snapshots.

| Dataset | Size | Source | Recoverable? |
|---|---|---|---|
| **Package tamper** — `data/siamese/` | 889 MB | **hand-photographed, 120 imgs / 10 orders** | 🔴 **NO — irreplaceable** |
| Ingredients — 1,896 imgs | 139 MB | Roboflow `gauravs-workspace-askiq/fraud-v2-gcy48` v6 | ✅ `download_roboflow.py` |
| Spillage — 680 imgs | 36 MB | Roboflow `spill-mcspt` v3 | ✅ `download_roboflow.py` |
| Foreign object | — | Roboflow `insect-kuend` v1 | ✅ `download_roboflow.py` |
| FoodSeg103 — ~6,900 imgs | 1.2 GB | HuggingFace parquet | ✅ `download_foodseg.py` |
| `ingredients_merged` | 745 MB | derived | ✅ `build_merged_dataset.py` |
| `spillage_prepared` | 36 MB | derived, seed 42 | ✅ `prepare_dataset.py` |
| `backend/siamese/data/*.pt` | 151 MB | derived from `data/siamese/` | ✅ `step3_features.py` |

### 🔴 `data/siamese/` — read this before any cleanup

120 photographs, 10 orders (`O001`–`O010`), ~12 angles each. Food packed into
bags and photographed sealed, then opened/tampered and photographed again.

- **No public dataset of this kind exists.** This is why the tamper verifier is
  the project's novel contribution — and why it is validated on only 10 orders.
- **It is gitignored for size, so git is not a backup.** It exists on one
  machine unless deliberately copied elsewhere.
- Everything in `backend/siamese/data/` (features, embeddings, `pair_scores.csv`,
  `hybrid_config.json`) is derived from it. Lose the images and the verifier can
  never be refit, re-tuned or extended — only run with the coefficients already
  committed.
- ✅ **Covered as of 2026-12-01: held on two devices.** Keep the second copy
  current when the 30 new orders are shot (see `ROADMAP.md` Phase 5).

### Prerequisites for recovering anything else

- **`ROBOFLOW_API_KEY`** must be stored outside this repository. Without it,
  nothing labelled is re-downloadable, and re-labelling 1,896 images by hand is
  the only alternative.
- Roboflow workspace access: `gauravs-workspace-askiq` (confirmed accessible).

### The project's real boundary — and the honest answer to it

Added 2026-12-03. **This is the question a reviewer will ask**, and it is worth
rehearsing because the strong answer and the weak answer sound similar.

**The attack:** order 3 burgers, receive 3, hide 1, claim 2 arrived. The
restaurant photographs a *sealed* bag, which carries no information about its
contents. The claim is **unfalsifiable by construction** — no model solves it,
because no amount of training data recovers information that was never
captured.

**The weak answer** is "the trust score handles it." It does not survive the
follow-up: *they can open a new account.*

**The strong answer** has three parts:

1. **Move the evidence to where it is observable.** Photograph the bag *open*
   at dispatch. The restaurant already takes one dispatch photo; taken before
   sealing it shows every item, and the claim becomes a two-photo comparison
   using the detector that already exists. *(Planned — see ROADMAP.)*
2. **Make a new account a cost, not a reset.** A fresh account currently starts
   at 100 and is given the benefit of the doubt on its first unverifiable
   claim, when it is the highest-risk profile on the platform. Probationary
   starting trust turns account-burning into a loss for the attacker.
   *(Planned.)*
3. **Bound the residual loss rather than chase it.** Built:
   `goodwill_cap_per_window`, Rule A (one refund per order),
   `max_refund_percentage`. Some leakage is a cost of doing business.

Worth knowing for the same conversation: the incumbents dedupe on **payment
instrument, device and address**, not on the account — a new email is free, a
new card and flat are not.

**Framing for an interview:** leading with "this is information-theoretically
unfalsifiable, so here is where I moved the problem" is a stronger position
than claiming detection coverage the evidence cannot support. It is the same
discipline as the absence rule elsewhere in this project.

### Cleanup performed 2026-12-01

Deleted as recoverable: `data/foodseg103_raw/`, `data/ingredients_merged/`, and
the `train/valid/test` image directories under `data/ingredients_detect/` and
`data/spillage/`, plus `data/spillage_prepared/`. Provenance files (`data.yaml`,
Roboflow READMEs) were kept — they are the re-download recipe.

> ⚠️ **One thing that cleanup broke, fixed 2026-12-02.** The intent was to keep
> every `data.yaml`, but `.gitignore` excludes `data/ingredients_merged/`
> wholesale, so that directory's `data.yaml` — the **104-class list** — was
> never tracked and went with the directory. `detector_classes.py` read it at
> runtime, so the backend lost the ability to validate any menu mapping: 12
> tests failed and the restaurant ingredient picker would have been empty. The
> surviving `data/ingredients_detect/data.yaml` is **not** a substitute — it is
> the pre-merge Roboflow project, with 53 classes.
>
> Recovered from the names embedded in `backend/ingredients_detect/best.pt`
> (which *is* tracked) and written to
> **`backend/ingredients_detect/classes.yaml`, which is committed.** The lesson
> is the general one: the backend had a runtime dependency on a generated,
> gitignored artifact, and no test caught it until the artifact was gone. Build caches,
`__pycache__`, `.DS_Store`, `.pytest_cache`, `frontend/.next` and test-run
evidence were also removed. **~2.1 GB reclaimed (5.2 GB → 3.1 GB, of which
`venv/` is 1.6 GB and `node_modules/` 299 MB); `data/siamese/` untouched.**

Training artefacts were rescued from the gitignored `runs/` into
`docs/training_results/ingredients_yolov11s_food_v2/` and are now committed.

---

## 11. Where things live

| Path | What |
|---|---|
| `docs/COMPLAINT_SYSTEM_DESIGN.md` | The full decision record — 900 lines, source of truth |
| `docs/ML_RETRAINING_NOTES.md` | ML phase work order: model bugs, improvements, post-retrain checklist |
| `docs/SETUP.md` | Fresh-machine setup and troubleshooting |
| `docs/TEST_PLAN.md` | Manual demo scenarios, grouped A–G |
| `docs/training_results/` | Recorded model metrics |
| `backend/services/decision_engine.py` | All money decisions, deterministic |
| `backend/services/verification_pipeline.py` | Model routing and the package chain |
| `backend/services/llm_orchestrator.py` | Groq layer and its guardrails |
| `backend/services/fraud_score_service.py` | Trust ledger |
| `backend/services/refund_service.py` | Refund invariants |
| `backend/siamese/data/hybrid_config.json` | Package verifier coefficients and CV results |
| `frontend/src/components/ComplaintChat.tsx` | The complaint conversation UI |
| `frontend/src/app/demo/` | Model console, served by the product at `/demo`. Unauthenticated, rate limited, stores nothing. Backed by `backend/api/demo.py`. |
