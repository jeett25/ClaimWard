# Model selection — every metric, old vs new, and why each choice was made

Phase 4 closed 2026-12-05. Four models, four decisions. The rule agreed before
any result came in: **a retrain that cannot be shown to be better is not
deployed.** Two retrains won, one was rejected for being unmeasurable against
its predecessor, and one model was not retrained at all.

The honest summary is shorter than the tables: **the published numbers for this
system were optimistic, and three of the four models are now measured properly
for the first time.** Two of them are genuinely good. One is weak and known to
be weak. One is unresolved.

---

## 1 · Spillage — **replaced**

| metric | old (deployed Nov 20) | **new (Phase 4)** |
|---|---|---|
| published mAP@50 | 0.98 | — |
| mAP@50, reproduced on its own split | **0.7401** | — |
| mAP@50, grouped 5-fold | not measurable | **0.8395 ± 0.0557** |
| mAP@50 on `spill` class | not measurable | **0.9496 ± 0.0313** |
| fold range (`spill`) | — | 0.904 – 0.981 |
| precision / recall | — | 0.8421 / 0.7640 |
| recall on `spill` | — | 0.894 |
| imgsz | 768 | **640** |
| training data | ~80% of 262 photos | all 262 |

**Why replaced.** The 0.98 does not reproduce. Scoring the deployed weights at
the 768 they were trained for, on their own test split, gives **0.7401** — and
that split is leaky: **63 of 68 test images share a source photo with training**,
so even 0.7401 is partly memorisation. The 0.98 was almost certainly the
training loop's best-epoch validation score, a maximum over a noisy sequence and
biased upward by construction.

The new model is not provably *better* — no clean held-out set exists for the old
weights, because they trained on nearly every source photo. It is the only one of
the two that can be described truthfully, it is trained on at least as much data,
and 0.9496 on the class that drives the refund is a real number with a fold
spread behind it.

**Caveat worth publishing:** `neat` scores far below `spill`, which pulls the
all-class 0.8395 down. For this product that is the right trade — a missed spill
costs a wrong refusal, a missed `neat` costs almost nothing.

---

## 2 · Foreign object — **replaced**

| metric | old (deployed Nov 20) | **new (Phase 4)** |
|---|---|---|
| mAP@50 | 0.586 (27-image test split) | 0.5005 ± 0.030 (grouped 5-fold, 266) |
| mAP@50-95 | — | 0.2927 |
| precision / recall | 0.8495 / 0.5189 | 0.6800 / 0.4881 |
| `foreign_object` presence recall | **0.200** | **0.338** |
| `insect` presence recall | **0.478** | **0.587** |
| CPU latency | 1.00× | **0.47×** |
| imgsz | 768 | **512** |
| training data | ~80% of 266 photos | all 266 |

**Why replaced, despite lower mAP.** mAP is the wrong metric for what this model
decides. The decision engine asks one question of it: *is there something in the
food?* A missed contaminant sends a real complaint to `MANUAL_REVIEW` with
`safe_conf` 0.000 — in the Phase 4 ladder run, **0 of 16** contaminated photos
produced a correct verdict. Presence recall is therefore what carries the cost,
and 512 is substantially better on it while running 2.15× faster.

The two mAP figures are also not comparable: 0.586 is one draw from a 27-image
split, and the new model trained on those 27 images, so no fair head-to-head is
possible in either direction.

**An earlier conclusion of mine was wrong and is recorded here deliberately.**
Notebook 1's resolution sweep suggested 640/768 beat 512, and a 768 training arm
was added on that basis. The grouped k-fold proved the opposite. The sweep was
measuring train/test mismatch — scoring 768-trained weights at 512 — not
resolution.

**Both detectors are weak in absolute terms.** This is a choice between two poor
models on the axis that matters, not a solved problem. Improving it needs more
contaminated photographs, not more epochs.

---

## 3 · Package verifier (DINOv2) — **unchanged, re-verified**

No retrain was possible or needed: this model **trains no network.** It is a
frozen DINOv2 ViT-B/14 feature extractor with a three-input logistic regression
on top.

| metric | value |
|---|---|
| F1 (changed class) | **0.8706** |
| balanced accuracy | **0.7990** |
| ROC-AUC | **0.8258** |
| changed-condition recall | **0.8480** |
| untouched passed | 0.7500 |
| changed precision | 0.8945 |
| confusion | tn 212, fp 38, fn 25, tp 75 |
| protocol | leave-one-order-out, 10 orders, 350 pairs |
| backbone | `dinov2_vitb14_reg` @ 448px |

Re-ran the full pipeline on 2026-12-05 (`step3_features.py` → `step4_scores.py`
→ `step5_fit.py`). It reproduced `hybrid_config.json` **byte-identical** and left
no tracked file changed.

**This is the strongest and most honestly measured model in the system.** Leave-
one-order-out means no package contributed to its own evaluation.

Per-feature standalone AUC:

| feature | AUC | fitted weight |
|---|---|---|
| patch similarity | **0.838** | +0.725 |
| patch worst-decile | 0.823 | **+0.771** |
| global similarity | 0.690 | +0.208 |
| all three combined | 0.826 | — |

**Open lead:** patch similarity *alone* (0.838) beats the three-feature hybrid
(0.826). Global may be adding noise, or the combination is mildly overfitting on
10 orders. Dropping `global_similarity` is a one-line change. Not applied — AUC
ignores the ≥80%-changed-recall constraint the shipped threshold enforces, so
this needs testing, not assuming.

**Weakest orders:** O002 (AUC 0.616) and O008 (`same_recall` 0.40). Both pass
changed packages well and over-flag untouched ones, which is the safe direction.

---

## 4 · Ingredients — **not replaced** *(decided 2026-12-05, notebook 4)*

| metric | deployed (104 classes) | nb3 attempt (52 cls) | nb3b (768) |
|---|---|---|---|
| mAP@50 | **0.4304** | 0.2847 | abandoned, 0.20 @ ep 22 |
| mAP@50-95 | 0.3228 | — | — |
| precision / recall | 0.4960 / 0.4364 | — | — |
| imgsz | 768 | 640 | 768 |

**The 0.4304-vs-0.2847 comparison is invalid** and was wrongly called a
regression at the time. The deployed model has **104** classes and the attempt
had 52; a mean over 104 and a mean over 52 are different measurements.

**Three defects, all found after the fact** (full detail in
`ML_RETRAINING_NOTES` §10):

1. The staging code deleted the *boxes* of cut classes while copying **every
   image** in, so unlabelled food became implicit background and the model was
   trained to suppress real detections. The signature was already measured and
   misread: `correlation(objects-per-image, count bias) = -0.957`.
2. FoodSeg103 is a segmentation set with its own 103-class vocabulary. Unioning
   it with a detection set produces unlabelled positives in both directions —
   the same poisoning, arising independently.
3. Its polygon→box conversion can collapse disjoint instances of one class into
   one box, destroying **counting**, which is what this product does.

`notebooks/04_ingredients_clean.ipynb` addresses all three: Roboflow v7 only,
31 menu classes read from `demo_catalog` at runtime plus one `other_food` sink,
**no box and no image ever deleted** (asserted), at 640.

**Decision rule, fixed in advance:** the notebook's §8 runs both models on
identical images scored on shared classes. If the deployed model wins, it stays
and 0.4304 is published with its long-tail caveat. If the new model wins, two
frontend strings saying "104 classes" change with it.

### Verdict: the deployed model stays. The margin was an artifact.

Notebook 4 completed cleanly — 114 epochs, early-stopped at 84, **2338 boxes in
and 2338 out**, so the poisoning that cost three runs is gone by construction.
The run reports a win:

| | deployed (104 cls) | this run (32 cls) |
|---|---|---|
| mAP@50, 24 shared menu classes, identical images | 0.2998 | **0.3280** |
| classes won | **13** | 9 |

**That +0.0282 does not survive inspection.** It is a per-class mean, and eight
of the 24 classes hold 16 of the 243 val boxes — 6.6% of the data taking a third
of the weight:

| slice | classes | boxes | plain mean Δ | **box-weighted Δ** |
|---|---|---|---|---|
| all shared menu classes | 24 | 243 | +0.0282 | **−0.0193** |
| PRIMARY (dish detection) | 10 | 96 | +0.0530 | **−0.0247** |
| PRIMARY + COUNTED (drive refunds) | 12 | 107 | +0.0486 | **−0.0184** |
| presence only | 12 | 136 | +0.0079 | **−0.0200** |

Decomposed, the eight classes with ≤4 val boxes contribute **+0.0560** and the
other sixteen — 93% of the boxes — contribute **−0.0278**. `rasgulla` has
**one** val box; it moves from 0.2487 to 0.9950, and 0.75/24 = **+0.031**
single-handedly exceeds the entire reported margin. On a single box, AP is
near-binary: one detection instead of one miss is the whole difference.

So the new model wins the per-class mean and loses the box-weighted mean on
**every** slice, including the two that matter commercially. That is not a
better model; it is a tie inside the noise of a 206-image, 357-box val set.
The fallback rule decides a tie: the previous model stays.

Note that the train-contamination caveat cuts both ways and does not rescue the
new model. The deployed model likely trained on some of these photos, so 0.2998
is an upper bound — which inflates its plain-mean loss *and* softens its
box-weighted win. It cannot turn a −0.019 into a win on its own.

**Consequences:** no weight swap, no `imgsz` change, and the two frontend
strings saying "YOLOv11s, 104 classes" (`app/demo/page.tsx:21`,
`components/landing/ModelCards.tsx:36`) stay correct.

### What the run was worth anyway

It produced the first *honest* measurement of this task, and that changes the
paper rather than the deployment.

**The 0.4304 is inflated by an ungrouped split.** Notebook 4 groups by source
photo (`stem.split(".rf.")[0]`) so every augmented variant of one photo lands on
one side. The deployed model's run did not. Roboflow v7 holds 1,309 images from
1,243 distinct photos, so variants of the same plate sat on both sides of its
split. The clean rebuild scores lower **because it is measured properly**, not
because it is a worse model — which is exactly the defect already recorded as
audit issue D1 for spillage, arising a second time and independently. Logged as
**D4**.

**Counting is still unreliable, and that is a product limitation.** The
objects-vs-bias correlation improved from −0.957 to **−0.610** — the sink fix
worked — but the notebook prints "near zero here means the poisoning is gone"
and **−0.610 is not near zero**. That printed claim is wrong; the residual is
ordinary class imbalance rather than missing-annotation poisoning, but the
effect on a customer is the same. Five COUNTED classes undercount by half an
item or more:

| class | images | presence recall | count bias |
|---|---|---|---|
| `medu vada` | 2 | 0.000 | −2.500 |
| `jalebi` | 1 | 0.000 | −1.000 |
| `kajukatli` | 1 | 0.000 | −1.000 |
| `paneer` | 20 | 0.150 | −1.000 |
| `roti` | 7 | 0.429 | −0.571 |

`paneer` is the one that matters: 20 images, and the model fails to see
delivered paneer **85%** of the time. An undercount on a COUNTED class means the
system tells a customer an item was missing when it was delivered, and refunds
it. The deployed model is no better here — its paneer AP@50 is 0.0481 against
the new model's 0.0571 — so this is a limitation of the *task and dataset*, not
a reason to prefer either weight. It belongs in the paper's limitations, and it
is why ingredient verdicts must keep routing to human review rather than
auto-refunding.

**Context the 0.4304 needs whenever it is published:** it is a mean over 104
classes, 24 of which have fewer than 10 test instances. Restricted to classes
with 100+ instances the mean mAP@50-95 is **0.408**, and the dishes the product
depends on score far higher — noodles 0.90, Sambhar 0.79, vada sambhar 0.78,
Medu Vada 0.72. A mean over a long tail is not a measure of usefulness.

---

## 5 · What is deployed now

| model | weights | classes | imgsz | archived predecessor |
|---|---|---|---|---|
| spillage | `backend/spillage_detect/best.pt` | 2 | 640 | `weights_archive/spillage_pre-phase4_768_2cls.pt` |
| foreign object | `backend/foreign_object_detect/best.pt` | 3 | 512 | `weights_archive/foreign_object_pre-phase4_768_3cls.pt` |
| ingredients | `backend/ingredients_detect/best.pt` | 104 | 768 | — |
| package verifier | `backend/siamese/data/hybrid_config.json` | — | 448 | — |

Both archives were checksum-verified before the overwrite.

`imgsz` is set per model in five files each, and in `backend/api/demo.py` it is
read from the adapter signature rather than restated — a single shared default
there had been running all three detectors at 768, which understated the two
that are not.

## 6 · What Phase 4 did not resolve

- **The fraud direction is unmeasured.** Every metric here is about catching real
  problems. Nothing measures a *fabricated* claim wrongly reaching `APPROVED`,
  which is what the system is named for.
- **`conf_high` = 0.65 is badly placed** for the foreign-object model, whose
  confidences rarely reach it. The threshold was never tuned against a measured
  distribution.
- **Foreign-object detection is weak** at 0.338 presence recall and needs data,
  not training.
- **`avocado` and `basil`** appear in nb3's class list but were never scored —
  zero validation boxes.
