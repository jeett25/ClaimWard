# FoodGuard — AI Complaint Verification Redesign

**Decision record. Agreed 2026-11-20.**
This is the single source of truth for the chatbot complaint flow, the model
routing, the trust/fraud scoring system and the evidence rules. If code and this
document disagree, one of them is a bug.

---

## 1. What is changing and why

The platform already works end to end: ordering, the order lifecycle, mandatory
camera evidence at dispatch and delivery, four trained vision models, a
deterministic decision engine and a refund ledger with hard financial
invariants.

What is being replaced is the **complaint intake**. Today it is a static form
(`/customer`, "Register AI Verification Complaint") where the customer picks a
category from a dropdown, types a description, attaches a photo — including from
their gallery — and one model runs. That is being replaced by a **conversational
agent** that interviews the customer, decides which model(s) to run, enforces a
timed live-camera capture, and explains its verdict in plain language.

Alongside it, a **trust/fraud score** is introduced for customers, delivery
partners and restaurants, so complaint history actually counts for something.

---

## 2. The evidence chain

Three photographs bind every order. All are **live camera captures**; gallery
upload is impossible in normal use.

| # | Stage | Who | Purpose |
|---|-------|-----|---------|
| 1 | Dispatch | Restaurant | Sealed package — the tamper baseline. Required before `READY_FOR_DISPATCH` |
| 2 | Delivery | Delivery partner | Sealed package at the door — the tamper mid-point. Required before `DELIVERED` |
| 3 | Complaint | Customer | The claim evidence. Timed capture, see §5 |

**Storage layout** — one folder per order, stage-prefixed:

```
storage/evidence/{order_number}/
    01_dispatch_<timestamp>.jpg
    02_delivery_<timestamp>.jpg
    03_complaint_{complaint_number}_try1.jpg
```

Each file keeps the existing treatment: decoded and re-encoded through PIL, EXIF
stripped, SHA-256 recorded, random filename, served only through the
authorisation-checked storage route.

### Known limitation, stated deliberately

The dispatch photo is of a **sealed package**, so no vision model can see the
food inside it. There is therefore **no photographic ground truth for order
contents**. A second "food before packing" photo was considered and rejected:
restaurants are busy and will not photograph twice. §6 explains how missing-item
claims are handled without that ground truth.

---

## 3. The complaint conversation

The customer opens **My Orders**, selects the problem order, and a chat opens.

1. Bot greets and offers **four options** (§4.0): items missing · spillage ·
   foreign object · something else
2. The ordered items are listed **with a description box on the same screen**;
   the customer picks the affected line and says what went wrong, and both
   arrive in one reply
3. The **LLM orchestrator** reads everything and either asks one follow-up
   question for genuinely missing information, or routes to the model(s)
4. **Timed camera capture** (§5)
5. Models run, the decision engine decides, the verdict is explained (§7)

> **The description used to be its own step, removed 2026-12-04.** The flow was
> `AWAITING_CATEGORY → AWAITING_ITEM → AWAITING_DESCRIPTION → AWAITING_PHOTO`:
> three prompts before photographing food that is going cold. The dish and the
> description are now one screen and one reply, so it is two.
>
> **The description stays required**, and it is worth being precise about why,
> because the obvious reason is wrong. It does **not** tell the detector what to
> look for:
>
> * `complaint_service.claimed_classes_for` derives the classes to check from
>   the **selected dish's menu mappings** — picking "2× Veg Burger" already
>   checks every ingredient class of a burger. The orchestrator's
>   `claimed_ingredients` is recorded in `conversation.llm_routing` and never
>   reaches the pipeline.
> * An excluded ingredient — *"I ordered it without lettuce and it was there"* —
>   comes from `order_items.exclusions`, recorded at **checkout**.
>   `menu_service.build_order_expectation` marks it `is_excluded`, and
>   `excluded_classes()` is what the engine looks for. That verdict works with
>   no description at all.
>
> What it genuinely decides is **a mis-pressed category button**: tap "an item
> was missing" but describe a spill and `routing.category` overrides the button.
> That, plus giving a reviewer the customer's own words on escalation, is the
> case for keeping it mandatory — not detector targeting.
>
> `AWAITING_DESCRIPTION` is retired but kept in the enum, and the reply handler
> still accepts it, so a conversation persisted mid-flight by the older build
> finishes instead of dead-ending.
>
> ⚠️ **One consequence to watch.** The "at most one follow-up" rule was
> expressed as `step == AWAITING_DESCRIPTION`. With that step gone the
> comparison would have been silently always-false and the follow-up could
> never have fired, so it is now an explicit `may_ask_followup` argument passed
> by the caller — the item step may ask, the follow-up answer may not.

The conversation is **persisted** (`complaint_conversations`,
`conversation_messages`). Abandoned conversations survive as `ABANDONED` rows, so
drop-offs are visible to the admin. On escalation the admin sees the full
transcript next to the photos.

### LLM orchestrator

- **Provider**: Groq, model `openai/gpt-oss-20b` (tool use + JSON *schema* mode,
  131K context, fastest model Groq lists). Configurable via `GROQ_MODEL`.
- **Key**: `GROQ_API_KEY` in `.env`.
- **Rate limits** (Developer plan, identical across chat models): 30 RPM,
  1K requests/day, 8K TPM, 200K TPD. Account-specific limits are at
  `console.groq.com/settings/limits`. Groq names a "Free Plan" but the public
  docs do not state which models it covers — unverified.

**The LLM has no financial authority.** This is an architectural guarantee, not
a prompt instruction. It may only:

- classify the complaint into one of the four model categories
- map the customer's words onto ingredient classes **that already exist in that
  order's expected list**
- decide whether a required piece of information is missing
- phrase the explanation of a decision already made

It can never approve, reject, set a refund amount or alter a score. Those come
from `decision_engine.py` and `refund_service.py`, which never read LLM output as
authority. Prompt injection in the description field therefore cannot move money.

**Guardrails on "Other"**: order complaints only. Anything else — delivery
queries, general chit-chat, "solve this equation", "suggest a movie" — gets a
fixed refusal: *"I can only help you with complaints about your order."* If the
free text does describe one of the four categories, it routes there and asks
whatever is still missing.

> **And if it does not, the conversation ends there — implemented 2026-12-04.**
> This was the hole in the guardrail. The refusal text existed, but the flow
> carried on regardless: an unroutable complaint still reached the camera, and
> because `ModelRegistry.get_adapter_for_category` has no mapping for `OTHER`
> it raised, `verification_pipeline` returned `FAILED`, and `decision_engine`
> turned a failed pipeline into `MANUAL_REVIEW` with `fault="NONE"`. So *every*
> complaint nothing could route reached a person, repeatably and at no cost to
> the claimant — the exact outcome §7 is written to prevent.
>
> `chat._decline_out_of_scope` now ends it instead. **One clarification is
> offered first** — the commonest reason the orchestrator cannot place a
> description is that it was brief, not that the problem is out of scope — and
> if the category is still unroutable after that answer, the conversation
> closes with `OUT_OF_SCOPE` and a message naming what *can* be checked.
>
> Three properties, each deliberate:
>
> * **No complaint record**, because the decline happens before the photo and
>   the record is only created after `precheck_photo`. Nothing to appeal,
>   nothing in the refund arithmetic, nothing blocking the order. The same
>   shape as the quality gate in §13, where a refused photograph "writes
>   nothing and scores nobody".
> * **No trust event.** Asking about a late delivery is not misconduct. The −2
>   `COMPLAINT_ABANDONED` in §5 is for an abandoned *complaint*; closing a
>   conversation writes no ledger row, and charging one here would penalise a
>   customer for a reasonable question.
> * **No lockout.** `complaint_eligibility` counts complaints, and none was
>   made, so a customer who described a real spill badly can start again at
>   once. The closing message says so.
>
> This also fixes the **Groq-unavailable** case, which was the worse half:
> `fallback_routing` keeps the selected category, so `OTHER` stayed `OTHER` and
> the escalation was not merely possible but guaranteed. Degradation is
> otherwise unchanged — a customer who picks a concrete category still
> completes the whole flow with no LLM, because that category is routable on
> its own.

**Graceful degradation**: if the key is missing, the call fails or the rate limit
is hit, the chat falls back to the deterministic path. The five buttons already
capture the category and the item picker already captures the item, so the flow
completes without the LLM. A demo must never die on an API hiccup.

---

## 4. Model routing and chaining

### 4.0 The package chain runs on every complaint

Tampering is **not** one of the options the customer is offered. It is not
something they can reasonably know: someone reporting a missing sweet has no
idea whether the bag was opened between the kitchen and their door.

So the package chain runs **first, on every complaint**, before the category
model. The detector then says *what* went wrong; the chain says *where*:

| Finding | Package opened in transit | Package arrived sealed |
|---|---|---|
| Spill confirmed | courier at fault | restaurant at fault |
| Foreign object confirmed | courier at fault | restaurant at fault |
| Item missing | claim supported, courier at fault | §6 unverifiable path |
| Food photo unreadable | claim supported anyway | manual review |

That last row matters: the package evidence does not depend on the food being
legible in the customer's photograph. A package opened before it arrived says
something true about the claim whatever the picture of the meal shows.

The customer sees **four** options: item missing, food spilled, something in
the food, something else.

| Complaint | Model after the chain |
|---|---|
| Items missing / incorrect / shortage | `ingredients_detect` (YOLOv11s, 104 classes), §6 |
| Food spillage | `spillage_detect` (neat/spill) |
| Foreign object | `foreign_object_detect` (safe_food/insect/foreign_object) |
| Other | LLM routes to one of the above, or escalates |

### 4.1 Package tamper — two comparisons, stage attribution

```
dispatch ──[A]── delivery ──[B]── complaint

A changed              -> tampered in transit    -> courier at fault, REFUND
A changed, B changed   -> tampered in transit    -> courier at fault, REFUND
A same, B changed      -> changed after handover -> REJECT
A same, B same         -> no tampering           -> REJECT
```

This replaces the current single dispatch-vs-complaint comparison, which cannot
tell where in the chain the damage happened and so can never attribute fault.

### 4.2 Quantity shortage chains into the tamper check

A short count in a photo proves nothing — the customer can simply photograph
fewer items than they received. So a count mismatch **does not auto-approve**. It
triggers the package check:

- package tampered → the shortage is credible → refund
- package intact → the items left the restaurant sealed and arrived sealed →
  §6 unverifiable policy applies

---

## 5. Timed camera capture

- The customer is **warned before the camera opens**: they will have a fixed
  window to take the photo.
- Default window **30 seconds**, changeable by the admin (§9).
- Live camera only. No gallery, no file picker.
- **Expiry kills the entire complaint.** The customer returns to the order list
  and starts again from step one. The conversation is stored as `ABANDONED` and
  the customer takes −2.
- Choosing an image from disk instead of the camera is governed by the
  **`dev_upload_enabled` admin setting**, not a build-time environment
  variable, so it is enforced server-side and can be changed without
  redeploying. Default ON during development (the sample images in `data/`
  drive the flow on a laptop); **turn it OFF for the presentation and for any
  deployment**.

  Its limit must be stated accurately: the server sees a *claimed* capture
  source and cannot prove a photo came from a camera, so a client that lies and
  claims `CAMERA` is not caught by this. It is an **operational control, not a
  security boundary** -- the capture token in §12 is the boundary. The two
  should not be conflated when presenting.
- The window is enforced **server-side** by a single-use capture token, not by
  the browser countdown — see §12.
- A captured photo passes the **quality gate** (§13) before any model runs. A
  quality failure grants a fresh window and is not a penalty.

---

## 6. Missing items — the expected-ingredient mechanism

### Where the ingredient list comes from

Each menu item maps to classes drawn **only from the 104 the model knows**
(`menu_item_detection_mappings`). The restaurant sets these in the menu form via
a constrained picker, with a per-ingredient count and an `is_primary` flag. A
restaurant cannot enter an ingredient the model cannot detect.

`is_primary` marks the class that represents the whole dish (`burger` for
"Crispy Veg Burger"); non-primary classes are components (`lettuce`, `tomato`).

**The recipe is shown to the customer (added 2026-11-21).** The ordering page
used to list only the ingredients the restaurant had marked *removable*, so an
edit in the restaurant console — adding `patty` to a burger, say — changed
nothing a customer could see, and the ingredient a complaint would be judged
against was invisible at the point of ordering. `/api/customer/restaurants/{id}`
now returns the full mapping list per dish (primary first, with counts) and the
menu card prints it as "Contains: …". The complaint path always read the
mappings live, so this is a visibility fix, not a behaviour change — but a
customer cannot reasonably be held to a recipe they were never shown.

**Dish photographs (added 2026-11-21).** A dish can carry its own photo:
`POST /api/restaurant/menu/{item_id}/image`, offered in the add and edit forms.
The bytes are decoded with PIL before being written, because
`/api/storage/menu/{file}` is public and unauthenticated — the one storage
route that is — so anything stored there is served to every visitor. Replacing
a photo deletes the dish's previous upload rather than orphaning it.

### Countable vs uncountable ingredients

Not every ingredient has a meaningful number. Each mapping therefore carries a
**measurement mode**:

| Mode | For | Checked by |
|---|---|---|
| `COUNTED` | discrete items: gulab jamun, roti, patties, buns | comparing numbers; supports a partial shortfall |
| `PRESENCE` | garnishes, sauces, grated or scattered things: spring onion, cilantro, cheese | "is it visible at all" |

Counting a garnish is noise -- the detector emits an arbitrary number of boxes
depending on how it scattered. A dish's **primary ingredient is always
`COUNTED`**, since a shortfall on it drives the refund.

### Expected multiset

```
expected[class] += min_expected_count × line.quantity      (COUNTED only)
```

2× Crispy Veg Burger (bun 1, burger 1, lettuce 1, tomato 1) + 1× Garden Salad
(salad 1, cucumber 1, tomato 1, carrot 1) gives:

```
{bun:2, burger:2, lettuce:2, tomato:3, salad:1, cucumber:1, carrot:1}
```

YOLO returns a detected multiset from the photo; the difference is the finding.
The check is **narrowed to what the customer actually claimed** rather than
auditing the whole order — far more robust than demanding the model see
everything.

### The absence rule — critical

**A vision model cannot prove absence.** At mAP@50 0.43, failing to detect cheese
is not evidence the cheese was missing. So:

- Conclude **missing** only when the detector could read the photograph at all
  — either another ingredient of that same dish was detected, or it recognised
  *something*. The quality gate has already rejected blurry and dark images, so
  anything recognised here means the picture is legible.

  The original rule required another ingredient *of the same dish*, which a
  one-ingredient dish can never satisfy: Gulab Jamun, Rasgulla, Jalebi and
  every other single-ingredient sweet could only ever come back inconclusive,
  and so never reached the package check either.
- If nothing from the dish is detected, the result is **inconclusive** — the
  customer is asked for a clearer photo. This does **not** burn a retry.
- "Not detected" is never by itself treated as "missing". Treating it that way
  would hand a refund to anyone who submits a blurry photo.

### Counting tolerance

The detector merges overlapping objects and misses occluded ones, so an honest
plate of 8 gulab jamun is routinely detected as 7. A shortfall is only a
discrepancy once it exceeds **15% of the expected count** — purely
proportional, with **no minimum**, and tunable from Admin → Settings
(`count_tolerance_percent`):

```
expected  1 -> tolerance 0    expected  8 -> tolerance 1
expected  3 -> tolerance 0    expected 16 -> tolerance 2
expected  4 -> tolerance 1    expected 20 -> tolerance 3
```

Without this, the system would pay out on detector error. It applies to
`COUNTED` ingredients only; `PRESENCE` is simply zero-or-more.

**Why there is no floor of 1 (fixed 2026-11-21).** The rule originally read
"15%, minimum 1". That floor silently destroyed the commonest genuine complaint
there is: three burgers ordered, two delivered satisfied `2 >= 3 - 1`, so the
finding came back `VERIFIED_PRESENT`, the decision engine took the "nothing is
missing" branch and told the customer their photo *showed* the burger. The
floor only ever mattered on crowded plates, where 15% already exceeds 1 on its
own — so removing it costs nothing and restores the short-delivery case. Below
seven expected items the allowance is now zero and one missing item is a
discrepancy, which then goes down the unverifiable path: refunded
proportionally for a trusted customer, at a −20 cost to their trust score
because a sealed package cannot prove the claim either way.

### Exclusions — the one claim that rests on positive evidence

A restaurant marks which ingredients are **removable**; the customer switches
them off when adding the dish to their cart; the choice is stored as rows on the
order line rather than as prose in `special_instructions`, which nothing can
check.

This matters more than it first appears. Every other content check fights the
fact that **absence cannot be proven** -- failing to detect cheese says nothing
about whether cheese was there. But if a customer ordered *without* spring onion
and the detector **finds** spring onion, that is a positive detection:

- no trust score needed
- no goodwill path
- no human

It is the most reliable verdict the system can produce, and the only one that
does not depend on the absence rule. The primary ingredient is never removable:
a burger without its burger is not an order.

### Claim magnitude — decided deterministically, not by the LLM

- **Major** — the claim matches an *order line item* (a whole burger missing,
  2 of 3 received). Value = item price × missing quantity.
- **Minor** — the claim matches an *ingredient class inside a line* (no cheese,
  no onion). Value is a fraction of the item.

### Refund amount for a verified shortage

| Finding | Mode | Refund |
|---|---|---|
| Primary ingredient, none detected | either | full item price |
| Primary, partial shortfall (6 of 8) | `COUNTED` | **proportional**: `price × missing / expected` |
| Non-primary missing | either | no money — goodwill path (§6 table) |
| Excluded ingredient **detected** | either | verified, restaurant at fault |

So 2 missing of 8 on a ₹200 dish refunds ₹50, and 4 of 8 refunds ₹100. A
customer short one piece of eight does not get the whole dish free, which is the
obvious thing for a reviewer to attack about a flat-rate rule.

### Refund scope — why only this path is proportional

**Refund proportionally when the evidence identifies the affected item; refund
the whole order when it cannot.**

| Category | Scope | Why |
|---|---|---|
| Missing / shortfall | **line, proportional** | Counting says exactly which dish is short and by how much |
| Excluded ingredient detected | **line** | The finding names the dish and the class |
| Food spillage | **whole order** | A photograph of a spill in a bag cannot say which containers leaked or what the leak reached |
| Foreign object | **whole order** | Contamination cannot be localised to one dish, and nobody eats the rest of a meal an insect came out of |
| Damaged packaging, opened in transit | **whole order** | The package is the unit of evidence; one opened in transit compromises everything inside it |

This asymmetry is **deliberate**, decided 2026-12-02, and not a proportional
rule that was left unapplied to the other three. It was initially recorded as a
bug — "one spilled dish in a ₹2,000 order refunds everything" — and that
framing was wrong: a leaked curry soaks whatever it was packed against, so the
premise that one dish was affected is itself unsupported by the photograph.

Because the whole-order branches look like an oversight beside the careful
proportional one, both halves are pinned by tests
(`test_a_confirmed_spill_refunds_the_whole_order_on_purpose`,
`test_a_confirmed_foreign_object_refunds_the_whole_order_on_purpose`, and
`test_a_shortfall_with_a_tampered_package_is_refunded_proportionally`) and the
rule is restated in `decision_engine`'s module docstring.

`order.refundable_amount` is set to `total_amount`, so a whole-order refund
returns the delivery fee too — correct, since a spilled or contaminated
delivery failed as a delivery.

### Who the refund is charged to

`refund_transactions.fault_party` records which party the evidence held
responsible (Phase 1c). Before that, attribution was computed by the package
chain, used to write the trust ledger, and then discarded — so the system could
say a courier was at fault but could not say which refunds to charge back to
couriers. That is the single most valuable output of the three-photo chain, and
the money ledger is where it has to live for the question to be answerable.

The column is **nullable with no backfill**: rows written earlier have no
recorded answer, and re-deriving one from a stored decision would put a guess
into a financial ledger. `NULL` means "not recorded"; the string `"NONE"` means
the models ran and attributed nobody. An admin override that names no party
records `NULL` rather than defaulting to the restaurant — Phase 2a's review
screen is where stating a party should become mandatory on an approval, since
by then the reviewer is looking at the whole evidence chain.

### Unverifiable claims — applies to the ingredient model ONLY

Because there is no sealed-package ground truth, the ingredient model will often
be unable to confirm or refute. Spillage, foreign object and tamper verdicts are
reliable and do **not** use this table.

| Claim | Customer trust | Outcome |
|---|---|---|
| Minor | ≥ 70 | **Goodwill**: apology, **no money refunded**, raised with the restaurant. Restaurant −1. Customer may still escalate to a human. Subject to the cap below |
| Minor | 50 – 69 | Rejected. No human route except the §7 appeal path |
| Major | ≥ 70 | Refund that item's amount. Customer −20 |
| Major | 50 – 69 | **Escalated directly to the admin** |
| Either | **< 50 (High Risk)** | **Rejected outright, no refund, no review queue** |

Below 70, nothing auto-approves: a major claim goes to a person, a minor one is
refused. Every real payout to a distrusted account has a human behind it.

Below 50 the account is High Risk and an unverifiable claim is simply refused,
major or minor. There is nothing for a reviewer to weigh — the package arrived
sealed — so the only input left is a record of claims the models already
refuted. An admin can still override it from the console. **This gate applies
to the unverifiable path only**: a confirmed insect, spill or in-transit tamper
is positive evidence and is refunded whatever the claimant's score.

With −20 per unverifiable major payout the arithmetic runs **100 → 80 → 60**:
two unprovable claims are paid, and the **third** arrives with a score of 60,
below the auto-approval floor of 70, so it goes to a person instead.

### Goodwill cap — closes the free-apology loophole

A minor unverifiable claim costs the customer nothing, which on its own would be
infinitely repeatable: claim a missing ingredient on every order, collect an
apology every time, and drain the restaurant's score for complaints nobody could
verify. So goodwill is rationed:

```
Goodwill #1  -> apology, customer  0, restaurant −1
Goodwill #2  -> apology, customer −5, restaurant −1
Goodwill #3+ -> REJECTED (cap reached), no human route
```

Counted over a **rolling 30-day window, per customer**.

---

## 7. Decisions, retries and escalation

### When a complaint may be raised at all

Three gates, enforced on the server and not merely by hiding a button:

| Gate | Why |
|---|---|
| The order must be **delivered** | Nothing to complain about yet |
| **No refund may already have been paid** | Rule A: one refund per order. Checking only for *remaining balance* is too weak — refunding a ₹280 item from a ₹310 order leaves ₹30 of delivery fee, which would keep the order open to another claim over the postage |
| **No complaint already open** | One at a time per order, so the trust ledger and the refund arithmetic cannot race each other |

When a gate blocks, the order shows the **reason** rather than a dead or absent
button: "This order has already been refunded (₹280.00)", "Complaint CMP-… is
with our team."

A **rejected** complaint does not close the order: nothing was paid, so the
customer may report a different problem. Repetition is handled by the trust
ledger (−18 per disproved claim), not by locking the order.


Outcomes: `APPROVED` · `REJECTED` · `GOODWILL_RESOLVED` · `CLOSED` ·
`ESCALATED` · `MANUAL_REVIEW`.

`CLOSED` carries a `closure_reason`: `TIMER_EXPIRED`, `DUPLICATE_EVIDENCE`,
`QUALITY_FAILURE` or `SCENE_MISMATCH`. A closed complaint is terminal and
involves no human; the customer may raise a fresh complaint.

### Explaining a decision

Two layers, and the split matters.

**Reasoning in plain language is never withheld.** The verdict card carries the
decision sentence, and a *"Why was this decided?"* panel expands into the
specific observations behind it — "we expected 8 × gulabjamun and found 6",
"the package matched its delivery photo". A decision a customer cannot
understand is indistinguishable from an arbitrary one.

**Visual evidence is gated** by the `visual_evidence_enabled` admin setting:
annotated detection boxes, the three-photo chain, and the per-stage package
comparison scores. **On for a demonstration**, where showing the working is the
point; **off in production**, where handing a claimant a map of what the
detector keys on tells them exactly what to game.

Both layers are produced by one builder (`evidence_report.build`), used by the
customer's verdict and by the admin console, so what a reviewer sees and what
the customer was told cannot drift apart. An **admin always gets the visual
evidence and the transcript** regardless of the setting: it controls what a
*customer* is shown, not what a reviewer may inspect.

**Retries**: a rejected or inconclusive verdict offers **one more photo attempt**
within the same conversation. A missed camera countdown is not a retry — it ends
the complaint entirely (§5).

*Implemented 2026-12-03 (Phase 2a).* It had been specified here since the design
was written but never built: `attempt_count` was set to 1 at creation and never
incremented, and the conversation was marked `COMPLETED` on **any** verdict, so a
second rejection within one conversation was impossible. The retry now reuses the
**same complaint** rather than filing a new one — `complaint_eligibility` would
refuse a new one anyway, and splitting the evidence and transcript across two
records is exactly what an escalating admin needs kept together. The limit comes
from `max_retries_before_escalation` (default 2), which also had no readers.

A complaint awaiting its second photo sits in **`AWAITING_RETRY`**, which is an
**open** status: without that a customer could abandon the retry and file a fresh
complaint on the same order, bypassing the two-attempt limit.

> ⚠️ **That open status had no way out, fixed 2026-12-04 (Phase 3a).** Being
> open is correct, but nothing ever closed it, so an unfinished retry blocked
> its order permanently — and `complaint_eligibility` reported the reason as
> "still being checked", which was untrue: the system was waiting on the
> customer. Two paths led there and both are now handled.
>
> * **The customer closed the assistant.** The conversation stayed `ACTIVE` and
>   was still usable, but nothing pointed back to it. `OrderOut` now carries
>   `resume_conversation_id` / `resume_complaint_number` — populated only when
>   the conversation is genuinely `ACTIVE`, so the control is never dead — and
>   the order shows a *Finish the complaint* banner that rejoins the
>   conversation. The assistant also confirms before closing on a pending
>   retry, since an attempt they were promised should not vanish in silence.
>   Rejoining loads the conversation directly: `/chat/start` would be refused
>   by the very gate that `AWAITING_RETRY` trips.
> * **The retry's capture window expired.** §5 says a missed window "kills the
>   entire complaint", and on a *first* attempt that is automatic because no
>   complaint exists yet — the record is only created after `precheck_photo`
>   passes. On a retry the complaint already existed and only the conversation
>   was abandoned, leaving an open complaint attached to a dead conversation
>   that could accept no further photo. `complaint_service.close_expired_retry`
>   now closes it as `CLOSED / TIMER_EXPIRED`, writing the
>   `COMPLAINT_ABANDONED` row (−2) that §5 already specified. It reuses
>   `_close`, so no new terminal path was introduced.
>
> The ordering matters: the expiry still returns **410** even if that closure
> fails. The 410 is the truthful answer about the window, and a bookkeeping
> failure must not turn it into a 500 — but it is logged at exception level,
> because the consequence is precisely the bug above.

### A non-final rejection carries no trust penalty

A rejection that still offers a retry is an **intermediate state, not an
outcome**, so it writes a zero-delta **`RETRY_OFFERED`** row rather than
`CLAIM_PROVEN_FALSE`. The append-only ledger stays complete, but a claim still in
progress moves nobody's score. The real event is written only when the complaint
becomes terminal.

The reason is concrete: the commonest cause of a *genuine* claim failing is a
poor photograph. Penalising the first rejection would charge −18 to a customer
who turns out to be right, and then need an admin to undo it. This mirrors the
existing `PENDING_REVIEW` treatment of an escalation — a complaint waiting on
something must not shift anyone's score — so it introduces no new concept.

One consequence worth stating: because no penalty is written, the trust score is
**identical** on attempt 2. Any rule gating the second attempt must therefore key
off the model's verdict and the stake, not off a re-read of trust.

### Escalation policy — exactly one route to a human

Every edge case that ends at a person is a case the AI did not resolve. If
unusable evidence, bad faith and bad luck all escalate, the admin queue becomes
the default path and the automation is decorative. So the design deliberately
terminates those paths itself:

| Situation | Resolution | Human? |
|---|---|---|
| Rejected once | One more photo attempt | No |
| **Rejected twice** | **Routed by stake and standing** — see below | **Sometimes** |
| Inconclusive photo | Retake, no penalty | No |
| 3 quality failures | `CLOSED / QUALITY_FAILURE` | No |
| Duplicate evidence twice | `CLOSED / DUPLICATE_EVIDENCE` | No |
| Scene mismatch twice | `CLOSED / SCENE_MISMATCH` | No |
| Timer expired | `CLOSED / TIMER_EXPIRED` | No |
| Nothing any model can check | `OUT_OF_SCOPE`, no complaint created | No |
| Goodwill cap reached | `REJECTED` | No |
| Minor unverifiable, trust < 70 | `REJECTED` | No |
| Major unverifiable, trust < 70 | `ESCALATED` | Yes — real money, no evidence |
| Model or inference failure | `MANUAL_REVIEW` | Yes — our fault, not theirs |

**The appeal path is kept deliberately.** It is what makes the system legitimate
rather than a black box, and it is the answer to "what if your AI is simply
wrong?".

> ⚠️ **Being rejected twice is not, by itself, enough to reach a person.**
> Routing on persistence is the wrong signal. A `REJECTED` verdict means the
> models were *confident* and the evidence contradicted the claim; the retry
> *added* evidence, so two confident rejections are not more doubtful than one.
> Meanwhile pressing on is free to the customer and uncorrelated with being
> right — so "rejected twice → human" would make the admin queue the default
> path and the automation decorative.
>
> The system already escalates on the signal that does predict a wrong answer:
> **its own uncertainty.** Nine paths in `decision_engine` route
> `MANUAL_REVIEW` / `ESCALATED` on low confidence, and those are untouched.
>
> For a *confident* second rejection, the route is decided by **stake and
> standing** — a high-value, whole-dish or food-safety claim, or a customer in
> good standing, reaches a person; a minor claim from a customer with a history
> of disproved reports does not, and is given the grievance address instead. In
> every case the verdict and its full reasoning are shown **first**, because
> most dissatisfaction is "I do not understand why", which an explanation
> answers and a review queue does not.
>
**Implemented 2026-12-03** in `backend/services/escalation_service.py`.

| Signal | Rule | Setting |
|---|---|---|
| Food safety | `FOREIGN_OBJECT` always reaches a person | — |
| Magnitude | `MAJOR` (a whole line item) always does | — |
| Stake | Claim value at or above the threshold does | `escalation_refund_threshold` (300) |
| Standing | Trust at or above the auto-approve floor does | `trust_auto_approve_floor` (70) |
| Otherwise | Grievance address, if one is configured | `grievance_contact_email` |

Note what is **not** consulted: `attempt_count`. Having been rejected twice is
the precondition for being here at all, not a qualification.

Eligibility is **frozen on the complaint at decision time**
(`complaints.human_review_eligible`) rather than recomputed on read. The
customer is told whether the route is open to them, and that promise must not
evaporate because their trust score moved afterwards — it is a commitment, not
a live query.

### Two request caps, different in kind

* **One request per complaint — unconditional.** Asking twice about the same
  complaint is not a second case.
* **One request per customer per window** — `human_request_window_days` (7).

`human_request_limit_enabled` switches off **only the second**, so the whole
flow can be exercised from a single account. It is an operational control, not
a security boundary — the same category as `dev_upload_enabled` — and defaults
to enforced, so forgetting to switch it back cannot leave a deployment
unlimited. A test asserts the per-complaint cap still holds while it is off.

A blocked request returns its reason in plain language ("You can request
another in 5 days"), never a dead or hidden control, and eligibility is
enforced server-side: the frontend not drawing a button is not a rule.

### What a customer gets when the ladder ends

Not a dead end, and not a promise that cannot be kept:

1. **The verdict and its full reasoning**, always (`evidence_report.reasoning_lines`).
   Most dissatisfaction is "I do not understand why", which an explanation
   answers and a review queue does not.
2. **The order stays open to a different problem** — a rejection pays nothing,
   so it does not close the order.
3. **The grievance address**, *only if one is configured*. An unmonitored
   address is worse than none, because it is a promise that will be broken, so
   with the setting empty the message simply omits it rather than inventing a
   route.

> There is deliberately **no 48-hour SLA in the code**. Nothing enforces it, and
> an unenforceable commitment asserted by software is worse than an honest
> silence. The admin queue shows each item's age instead, so the promise is at
> least visible to the person who has to keep it.

There is **no "talk to a person" button**. Offering one makes it the first thing
every customer presses.

**Escalation** lands in the existing admin portal as `ESCALATED`, carrying the
transcript, every photo attempt, each model's raw output and the current trust
scores of all three parties.

---

## 8. Trust / fraud scoring

### Principles

1. Every party starts at **100**. Scores are clamped to **0–100**.
2. **Every complaint writes one ledger row for each of the three parties**,
   whatever the outcome — including zero and positive deltas. The ledger
   (`fraud_events`) is append-only; the score on the profile is derived from it.
3. Deltas come from **fixed strict rules only**. No model confidence, no LLM, no
   heuristics feed the arithmetic.
4. **Only an admin may alter a score**, recorded as a `MANUAL_ADJUSTMENT` event
   with a mandatory reason plus an `AdminAuditLog` entry. No other role can touch
   it and no code path changes a score outside the rules engine.
5. **Admin-visible only.** Customers, restaurants and couriers never see any
   score — nothing to game.

> ⚠️ **Rule 5 has a prose channel, closed 2026-12-04 (Phase 3a).** Rule 4's
> mandatory reason on a `MANUAL_ADJUSTMENT` is written by an admin *while the
> score is on screen*, so "lowered to 40 for repeat claims" is a natural thing
> to type — and a downward adjustment has a negative delta, which is exactly
> the filter `/appeals/eligible` uses to decide what a party may contest. The
> number could therefore reach the appellant through the one endpoint built to
> keep it hidden. Nothing rendered that field until the party-facing appeal UI
> existed, which is why it had not surfaced.
>
> `api/appeals.py::_safe_reason` now withholds the reason text for
> `MANUAL_ADJUSTMENT` and `ADMIN_OVERTURNED_APPROVAL`. The event stays listed
> and stays appealable — the party learns an adjustment was made and may
> contest it, without reading the reviewer's note. Suppressed in the API rather
> than in the page so that no present or future client can surface it, the same
> reasoning as §8 rule 5's placement in `evidence_report`.
>
> **The one channel that remains is deliberate:** an appeal's `decision_note`
> *is* the reply to the appellant and must be shown. The admin form now says so
> and warns against quoting a score. That is a procedural control, not an
> architectural one — stated plainly because the distinction is the same one
> `dev_upload_enabled` carries in §5.
>
> Worth knowing: the existing leak test greps the response for `"score"`,
> `score_before`, `band` and so on. It checks for *key names*, so admin prose
> containing a number was never going to trip it. The test is not wrong; a
> free-text field simply cannot be guarded that way.

### Bands

| Band | Range |
|---|---|
| Trusted | 75–100 |
| Watch | 50–74 |
| High Risk | 0–49 |

### Event table

One event type per **outcome**, not per party: a single outcome moves all three
parties at once and in different directions (a disproved claim costs the
customer 18 points while *clearing* the courier and the restaurant), so the
deltas are a three-column matrix.

| Outcome | Customer | Courier | Restaurant |
|---|---|---|---|
| Restaurant fault verified — foreign object | +2 | 0 | −3 |
| Restaurant fault verified — missing item / spillage | +2 | 0 | −1.5 |
| Tamper in transit (A changed) | +2 | −18 | 0 |
| Model proved claim false | −18 | +0.5 | +0.5 |
| Changed after handover (A same, B changed) | −18 | +1 | +0.5 |
| Unverifiable **minor**, trusted → goodwill (1st in 30d) | 0 | 0 | −1 |
| Unverifiable **minor**, trusted → goodwill (2nd in 30d) | −5 | 0 | −1 |
| Unverifiable **major**, trusted → paid out | −20 | 0 | −0.5 |
| Inconclusive, better photo requested | 0 | 0 | 0 |
| Escalated to admin (pending) | 0 | 0 | 0 |
| Abandoned on timer | −2 | 0 | 0 |
| Duplicate evidence, 1st (warning) | 0 | 0 | 0 |
| Duplicate evidence, 2nd → complaint closed | −10 | 0 | 0 |
| Scene mismatch, 1st (warning) | 0 | 0 | 0 |
| Scene mismatch, 2nd → complaint closed | −10 | 0 | 0 |
| Admin overturns an approval | −20 | 0 | 0 |
| Clean delivered order, no complaint | +1 | +1 | +0.1 |

### Why the weights are asymmetric

Customers and couriers accumulate few events, so **−18** puts them at
100 → 82 → 64 → 46: the third strike reaches Watch, the fourth reaches High Risk.

Restaurants handle hundreds of orders, so large penalties would be unfair.
Their deltas are small **and** recovery is volume-proportional (+0.1 per clean
order). A kitchen doing 200 orders a month earns +20 back, so five confirmed
faults (−7.5) leaves it clean while a genuinely bad kitchen still sinks. The
admin additionally sees a **confirmed-fault rate per 100 orders**, which is
volume-independent and the honest way to compare a 50-order kitchen with a
500-order one.

### How the score is used

**Borderline cases only.** A clear model verdict is never flipped by a score. The
score decides what happens to cases that are *already* ambiguous: which branch of
the §6 unverifiable table applies, and whether a borderline result escalates to a
human rather than auto-approving.

**The three bands, on an unverifiable claim** (added 2026-11-21):

| Trust | Outcome | Money |
|---|---|---|
| ≥ 70 (`trust_auto_approve_floor`) | Approved as unverifiable, customer −20 | Proportional refund |
| 50 – 69 (Watch) | Escalated to the admin portal | None automatically |
| < 50 (`trust_band_watch`, High Risk) | **Rejected outright** | None |

A High Risk account is refused because there is nothing for a reviewer to look
at: the package arrived sealed, so the only thing on the table is a history of
refuted claims. The admin can still override any rejection from the console, so
this is not a dead end for a customer who has genuinely been let down.

**Trust never gates clear evidence.** A confirmed insect, a confirmed spill and
an in-transit package change are *positive* detections, and they are paid on
their own merits whatever the claimant's score. Gating them would mean a low
score became a licence to serve that customer contaminated food — which is both
indefensible and the obvious question to expect from a panel. A rejection only costs points when a model
**positively proved the opposite** (package intact, item visible) — never on an
inconclusive result. Genuine complaints therefore cost the customer nothing, and
an unfairly penalised account can be restored by an admin.

**Escalations write a `PENDING_REVIEW` row with zero delta.** The real event is
written when the admin decides, so a complaint waiting on a human never moves
anyone's score.

**An unverifiable outcome costs nobody anything.** `INCONCLUSIVE` carries zeroes
across all three columns. A claim the system could not check is not evidence of
bad faith, and penalising it would punish honest customers for the limits of a
sealed-package photograph. Points are only lost when something was actually
established.

---

### The account-cycling objection, and the answer to it

Added 2026-12-03. The sealed-bag claim is unfalsifiable (§15 / ROADMAP), so the
trust ledger is the mitigation — and the standing objection is *"they will just
make a new account."*

**That objection was correct, for a reason that is pure arithmetic.**
`UNVERIFIABLE_MAJOR_PAID` costs a customer −20 and the auto-approve floor is
70, so a fresh account at 100 landed on **80** — still above the floor. It
could collect a *second* unprovable payout, and only the third was refused. A
new account got **two** free payouts.

**The fix pays the first claim and makes the account spent.**

| | |
|---|---|
| Claim 1 | **Paid.** No human, no friction. An honest newcomer is served immediately. |
| Penalty | `unverifiable_new_account_penalty` (−35) while the account has fewer than `min_orders_for_established` (3) delivered orders |
| Result | 100 → **65**: under the 70 auto-approve floor, above the 50 High Risk floor |
| Claim 2 | **Escalated to a person** — not refused outright. The next claim deserves a reviewer, not a wall |
| Way back | Clean orders, +1 each. Five of them restore auto-approval |

Three things about this are deliberate:

**The starting score stays at 100.** "No history" is not "bad history". A lower
start would also reject an honest newcomer's *minor* goodwill claim, which is
the wrong trade — so the defence lives in the penalty, not the starting point.

**The first claim is paid rather than refused.** Refusing it escalates to a
reviewer who, seeing a new account with a plausible complaint and no evidence
either way, will usually approve it — buying queue load rather than safety.

**History counts.** An established customer's single unprovable claim keeps the
table value of −20; it should not cost a loyal customer the floor.

The economics matter more than the score: **to complain at all you need a
delivered order, which means you paid for food.** So cycling accounts is not
free — each attempt costs a real meal, and now returns at most one payout.

> ⚠️ **This only works because recovery must be earned.** The periodic refresh
> (§8) would otherwise hand +15 back after 90 days to an account that had done
> nothing, and the account could claim again — making the whole defence
> decorative. `score_refresh_service` therefore skips any subject whose most
> recent penalty is newer than their most recent `CLEAN_ORDER`. Recovery
> rewards good behaviour over time, not the passage of time.

**What this does not fix.** A determined attacker with a fresh payment method
and address still nets one payout per account. The real boundary is identity —
the incumbents dedupe on payment instrument, device and address, because a new
email is free while a new card and flat are not. Not built; named in the
ROADMAP.

---

## 9. Admin settings

A new Settings tab makes the existing-but-unread `application_settings` rows live:

| Setting | Default |
|---|---|
| Camera capture window (seconds) | 30 |
| AI confidence threshold — high | 0.65 |
| AI confidence threshold — low (noise floor) | 0.35 |
| Max retries before escalation | 2 |
| Max quality retakes before escalation | 3 |
| Blur threshold (variance of Laplacian) | 100 |
| Darkness / over-exposure thresholds | tunable |
| Goodwill cap per rolling 30 days | 2 |
| Duplicate evidence detection | ON |
| Device upload instead of camera (`dev_upload_enabled`) | ON in dev, OFF to present |
| Show customers the visual evidence (`visual_evidence_enabled`) | ON to present, OFF in production |
| Scene-consistency floor (package claims) | 0.20 |
| Ingredient count tolerance (`count_tolerance_percent`) | 0.15 |
| Trust band boundaries | 75 / 50 |
| Fraud event weights | §8 table |

`decision_engine.py` once hardcoded 0.35 / 0.65 and ignored these rows. It now
reads them — **both**, as of Phase 2d.

**What the low threshold does.** It is a *noise floor*, not a second verdict
band. A detector reporting "spill detected" at 0.02 confidence has not found a
weak signal, it has found noise, and routing that to a person fills the review
queue with nothing. Below the floor the positive detection is disregarded and
the remaining evidence decides.

It deliberately does **not** turn low confidence into a rejection. The absence
rule still holds — a vision model cannot prove absence — so a disregarded
detection falls through to the neat/safe confidence check, or to
`MANUAL_REVIEW`, and never straight to `REJECTED`. A test pins exactly that.

### Settings added since

| Setting | Default | What it does |
|---|---|---|
| `escalation_refund_threshold` | 300 | Stake above which a confident rejection still reaches a person (§7) |
| `human_request_window_days` | 7 | Cross-complaint cap on human-review requests |
| `human_request_limit_enabled` | true | Switches off *only* that window, for single-account testing. Operational control, not a security boundary |
| `grievance_contact_email` | *(empty)* | Shown when the escalation ladder ends. Empty means the route is omitted rather than invented |
| `score_refresh_interval_days` | 90 | Trust recovery period (§8) |
| `score_refresh_recovery_points` | 15 | Points moved *toward* 100 per interval — decay, never a reset |
| `appeal_cooldown_days` | 30 | Wait after a decided appeal before another may be raised |
| `complaint_velocity_cap` | 3 | Cross-order claim cap per customer; 0 disables |
| `complaint_velocity_days` | 7 | The rolling window for that cap |
| `max_refund_percentage` | 100 | Ceiling on an **automated** payout. Admin overrides are not bound by it — an override exists to handle what the rules got wrong |

**Removed:** `auto_approve_threshold`. It had no readers and, unlike the low
confidence threshold, no entry in this table — so nothing promised it did
anything, and a key an admin can edit to no effect is worse than no key.

---

## 10. UI requirements

- **Fully responsive** — phone, tablet, laptop, large desktop. The customer flow
  is phone-first (that is where the camera lives); the admin console is
  desktop-first but must not break on a tablet.
- **Professional visual quality**, consistent with the existing olive/cream
  palette.
- The old complaint form is **deleted**, not hidden.
- The standalone Streamlit console was removed on 2026-12-04. Its job moved to
  `/demo` in the product, which runs the same four models with no order, no
  account and nothing stored.

---

## 11. Build order

| Phase | Contents |
|---|---|
| 1 | Schema, enums, settings service, per-order storage naming, re-seed |
| 2 | Ingredient mappings — restaurant picker UI + API, `/system/detector-classes` |
| 3 | Verification pipeline — adapter rework, two-comparison tamper, chaining, absence rule |
| 4 | Fraud score — ledger, events, bands, admin adjustment |
| 5 | LLM orchestrator + chat API (needs `GROQ_API_KEY`) |
| 6 | Chat UI — timed camera, verdict cards, evidence toggle |
| 7 | Admin — settings tab, scores, transcripts, annotated images |
| 8 | Tests updated (the complaint-form test breaks by design) |

Each phase is independently testable. The database is wiped and re-seeded at
phase 1; test orders and complaints are lost, nothing else.

---

## 12. Evidence integrity

### Camera capture is a usability control, not a security boundary

Blocking gallery upload in the browser stops AI-generated and previously saved
images **for anyone using the UI**. It does not stop anyone who calls the API
directly with their session cookie:

```
POST /api/customer/complaints   photo=<any file>
```

This is the most likely "I can break your system" question in a review, and the
answer must be server-side enforcement, not a JavaScript countdown.

### Capture token

When the customer opens the camera, the server issues a **single-use token bound
to that complaint attempt, expiring in 30 seconds** (the configurable capture
window). An upload without a valid, unexpired, unused token is rejected.

This enforces the timer **on the server** rather than trusting the client clock,
defeats casual API replay, and makes every capture attempt individually
accounted for.

### Duplicate detection (SHA-256)

Every uploaded image is already hashed with SHA-256 in `evidence_service.py` and
stored in `sha256_hash` — currently written but never read. It becomes an indexed
lookup at complaint time: **if this exact fingerprint has been submitted before,
anywhere on the platform, by anyone**, the photo is refused.

Two files share a SHA-256 only if they are byte-for-byte identical, so there is
no false-positive risk.

**Catches**: a saved photo reused on a later order; a photo shared between
accounts; two customers using the same image found online; the same file
resubmitted across attempts.

**Does not catch**: a re-saved, cropped or re-compressed copy (one changed pixel
changes the whole fingerprint); a newly taken photo of the same scene;
photographing a screen. Present it as **reuse detection, not authenticity
proof** — overclaiming here is what a reviewer will catch.

A perceptual hash was considered and rejected: two honest photos of the same dish
from the same restaurant look genuinely alike, so the threshold either
false-accuses customers or catches nothing SHA-256 missed.

**Scope: complaint evidence only.** Dispatch and delivery photos are excluded.
Restaurant-side reuse (a kitchen photographing the same package for every order)
is a real fraud vector but is deliberately left as future work — including it
would flag every seeded demo order, since those reuse the same sample images.

**Outcome — terminates without a human:**

```
Duplicate #1  -> photo rejected, "this photo has already been used,
                 please take a fresh one" -> fresh window, retake
Duplicate #2  -> CLOSED / DUPLICATE_EVIDENCE, customer −10
                 customer may raise a new complaint
```

The first is a free warning; the second is deliberate reuse. With camera-only
capture a duplicate cannot really occur by accident, so −10 sits between
abandoning a complaint (−2) and a claim a model positively disproved (−18).

**Toggle: `duplicate_detection_enabled` in the admin Settings tab, default ON.**
Deliberately a separate switch from `dev_upload_enabled`, because demonstrating
duplicate detection requires uploading the same file twice — if the two were
linked the feature could never be shown. Running scripted demo scenarios
with repeated sample images means turning this off; showing the fraud catch means
turning it on.

**Turning it off before a demo matters.** Because a second duplicate now closes
the complaint outright rather than escalating, re-running a scenario with the
same sample image will dead-end the flow rather than degrade gracefully.

Hashes are recorded regardless of the toggle, so enabling it later applies
retroactively to everything already stored.

### Scene-consistency floor

For **package-tampering claims only**, the DINOv2 similarity between the delivery
photo and the complaint photo is already computed. Genuine tampering produces a
*moderate* drop; an unrelated image produces a *catastrophic* one. Below a floor
the system concludes "this does not appear to show the same order".

Handled exactly like a duplicate: the first breach rejects the photo and asks for
a retake, the second closes the complaint (`CLOSED / SCENE_MISMATCH`). No human
involved.

Not applicable to spillage or foreign-object claims, where the customer
photographs unpacked food that legitimately looks nothing like a sealed bag.

### Screen re-photography — explicitly not solved

Photographing another device's screen is a presentation/replay attack and is an
**open research problem**. Moiré-pattern detection was considered and rejected:
weak on high-DPI screens, and it false-positives on patterned fabric — including
the bedsheet the package dataset was shot on.

The position to defend is architectural: **no single photo decides anything.** A
complaint photo is weighed against two photographs taken by two other people at
two other times that the customer never had access to, plus that customer's
complaint history. The system is built not to depend on photo authenticity.

---

## 13. Photo quality gate

Poor photos previously degraded silently: a dark or blurry image simply yielded
fewer detections, which is indistinguishable from "the item was missing". Four
cheap OpenCV checks now run **before any model**:

| Check | Method | Catches |
|---|---|---|
| Blur | Variance of the Laplacian | Out of focus, motion blur |
| Darkness | Mean luminance + histogram clipping | Badly lit room |
| Over-exposure | Blown-highlight percentage | Flash glare, direct sunlight |
| Resolution | Minimum pixel dimensions (200) | Thumbnails only — the detector runs at 768px and upscales, so a 300px photo is perfectly analysable |

All four thresholds come from `settings_service.DEFAULTS`; the no-database path
reads the same values rather than repeating them, which is how a second copy
ends up disagreeing with the configured one.

On failure the customer is told **specifically** what is wrong ("too dark to
analyse, please retake in better light"), gets a **fresh capture window**, and is
**not** penalised — it is not a rejection and does not burn a retry.

A refused photograph is a problem with the **evidence**, not a verdict on the
claim. So the checks run **before a complaint record is created at all**:
nothing is written, nothing is scored, and the conversation simply returns to
the camera step with the reason and the number of attempts left.

**Cap: 3 quality failures** (2 for a reused photograph — with camera-only
capture a duplicate cannot really happen by accident), then the complaint is
closed (`CLOSED / QUALITY_FAILURE` or `DUPLICATE_EVIDENCE`). No human, no
penalty, and the customer is free to start again.

Retakes are counted from the transcript rather than a column, so the number of
attempts is always consistent with what the customer can see.

Thresholds live in the Settings tab so they can be relaxed if the demo room is
badly lit. **Set them too strict and a genuine customer in a dim flat loops and
gets closed out** — this is the one place where tightening the rules punishes
honest users, so the defaults should be generous.

This also answers "what if your model just fails?" — a model is never run on an
image it cannot read.

---

## 14. Performance

DINOv2 ViT-B/14 at 448px is the slowest part of the pipeline, and the two-
comparison tamper check needs **four** image encodings. On a laptop CPU that is
tens of seconds with the customer watching a spinner.

**Dispatch and delivery embeddings are therefore computed at upload time** and
stored alongside the evidence record. Those photos exist hours before any
complaint, and nobody is waiting on that request. Complaint-time work drops from
four encodings to one.

---

## 15. Database and storage

### PostgreSQL in production, SQLite in tests — and nowhere else

The project ran on **SQLite** (`foodguard.db` in the project root). It moved to
**PostgreSQL** in Phase 1. `psycopg2-binary` was already in `requirements.txt`
and installed; Postgres 17.11 is available locally.

```
createdb foodguard
DATABASE_URL=postgresql://localhost/foodguard      # .env
```

**`DATABASE_URL` has no default** (Phase 1b, 2026-12-02). The app refuses to
start without one, and the SQLite fallback that used to be there is gone. The
reason is specific: a SQLite fallback is worse than no fallback, because a
deployment with the variable unset would start *successfully* on a file on an
ephemeral container disk, serve real orders and refunds, and lose all of it on
the next restart — with no error anywhere to notice. Refusing to boot turns a
silent data-loss bug into an obvious configuration one.

`session.py` keeps its SQLite branch, reached only by `tests/conftest.py`,
which sets `DATABASE_URL` at its own throwaway file. That is deliberate and
permanent: it is why 81 tests run in about 22 seconds with no database server
and will run in CI without a service container. It is not a deployment surface
— the Docker image copies `backend/`, `data/`, `scripts/` and `alembic/`, not
`tests/`.

The gap this leaves is worth naming: SQLite exercises neither `NUMERIC(10,2)`
precision nor real row locking, which are two of the four reasons for moving to
Postgres below. The money and concurrency tests therefore do not yet prove what
they claim. The fix is to run the same suite a second time against Postgres in
CI — adding a run, not removing SQLite.

**Why it matters, in order of importance:**

1. **Money precision.** SQLite has no native DECIMAL. SQLAlchemy round-trips
   `Numeric` columns through floating point and warns about rounding errors. For
   a system whose central claim is strict financial refund invariants, float-
   backed money columns are a weakness in exactly the wrong place. Postgres has
   true `NUMERIC(10,2)`.
2. **Lock contention during inference.** `submit_and_process_complaint()` opens a
   write transaction, runs DINOv2 and YOLO for several seconds, then commits. On
   SQLite that holds a *database-wide* write lock for the whole inference, so a
   restaurant or courier action in another tab can fail with "database is
   locked". Postgres locks rows, not the database. The transaction is also
   restructured in Phase 3 so it no longer spans inference.
3. **`with_for_update()` becomes real.** On SQLite it is a silent no-op, which
   makes the README's "transactional row locking" claim untrue of what runs.
   Note that the refund invariant never depended on it — it is enforced by the
   atomic conditional `UPDATE ... WHERE refunded_amount + :amt <=
   refundable_amount`, which is correct on both engines. That is the accurate
   answer if asked.
4. **Hosting.** Managed platforms provide Postgres; SQLite on an ephemeral
   filesystem is wiped on every redeploy.

### Derived files

An annotated detection image is written beside the photo it came from and has
**no database row of its own**. Anything serving it therefore authorises
against its source photograph (`annotation_service.source_path_for`), because
the storage route decides access by looking the path up in the database — a
derived file would otherwise always 404, and the customer's explanation panel
would show a broken image.

### Evidence storage

Photos and embeddings stay on local disk for now, behind a **thin storage
interface** so an object-store backend (S3 / R2 / Supabase Storage) can be
swapped in without hunting through file paths. This matters for hosting:
`storage/evidence/` has the same ephemeral-disk problem as SQLite and would be
wiped on redeploy.

**Embeddings are never stored in the database.** DINOv2 ViT-B/14 at 448px yields
1024 patches × 768 dims ≈ **3 MB per image** in float32. Two photos per order
across 100 orders is ~600 MB. They are written as **float16 `.pt` files beside
the photo** (halving the size), with only the path recorded in the database —
the same pattern the siamese pipeline already uses for `dinov2_features.pt`.

---

## 16. Open risks

Tracked honestly, because they will be asked about.

1. **No contents ground truth.** The dispatch photo shows a sealed package, so no
   model can see what was inside. Covered by §6, but it is a real limitation and
   should be presented as a deliberate trade-off, not hidden.
2. **Ingredient model mAP@50 0.43.** Mitigated by the absence rule: the model may
   only ever *support* a claim it can positively verify, never reject one by
   failing to see something.
3. **Tamper verifier validated on 10 orders** (LOO-CV, AUC 0.826, changed-recall
   0.848). The methodology is sound; the sample is small. More orders is worth
   more than any parameter change.
4. **Photo authenticity is not proven.** Live capture, the capture token and
   duplicate detection raise the cost of faking evidence; they do not establish
   provenance. See §12.
5. **The dispatch photo is not bound to the order's contents** — only to the
   order row. A restaurant could photograph a different package.
6. **Strict termination can trap honest users.** Quality failures, duplicates
   and scene mismatches now close complaints without a human, by design, to stop
   the admin queue becoming the default path. The trade-off is that a genuine
   customer with a bad camera or poor lighting can be closed out. Mitigated by
   generous quality thresholds and by letting them raise a fresh complaint
   immediately.
7. **Credentials in version control — resolved 2026-12-01.** `README.md` used to
   contain all ten seed passwords in plaintext and was committed. It now points
   at the generated `seed_credentials.md` instead, which is correctly gitignored.
8. **The package-tamper dataset is irreplaceable — mitigated 2026-12-01.**
   `data/siamese/` holds 120 hand-photographed images across 10 orders. It is
   gitignored for size, no public equivalent exists, and nothing in the repo can
   regenerate it. Every other dataset is a versioned Roboflow snapshot or a
   HuggingFace download and is recoverable; this one is not. It is now held on
   **two devices**, neither of which is this repository. The residual risk is
   that the second copy goes stale — it must be refreshed when new orders are
   photographed.
