# Technical paper audit — `Group-35_TechnicalPaper.pdf`

Audited 2026-12-05 against the repository and the completed Phase 4
measurements. Every claim below was checked against a file in this repo or
against the PDF's own text; nothing here is inferred.

**Summary: 22 issues — 5 critical, 10 major, 7 minor.** The paper reports an
ingredient-detection score more than double any honest measurement, describes a
data-handling practice that is false for *two* of its three detection datasets,
leaves every in-text citation broken, and *understates* the package verifier by
21 F1 points.

Read **A1 with D4 together** and **A3 with A3b** — in each pair the second item
changes what the correction should say, and fixing either alone leaves the paper
wrong in a new way.

> **Note on numbering:** there is no D2. The identifier is unused — nothing has
> been withheld or lost, so do not go looking for it.

| # | severity | issue |
|---|---|---|
| A1 | 🔴 critical | ingredient mAP@50 reported as 74.10%; every honest measurement is 30–33% |
| A2 | 🔴 critical | spillage score unreproducible and stated three different ways |
| D1 | 🔴 critical | claims augmentation touched only training data; it did not |
| D4 | 🔴 critical | the ingredient split leaks by source photo too — same defect as D1 |
| C1 | 🔴 critical | all six in-text citations render as `[?]` |
| B1 | 🟠 major | abstract says F1 67.72%, body and table say 57.72% |
| A3 | 🟠 major | package verifier understated by 21 F1 points |
| A3b | 🟠 major | global and patch-based similarity are ranked backwards |
| A4–A7 | 🟠 major | wrong CV method, pair count, recall, balanced accuracy |
| A8 | 🟠 major | "ten automated tests"; there are 284 |
| D5 | 🟠 major | counting is unreliable; 5 classes invent shortfalls, paneer 85% missed |
| E1 | 🟠 major | supervisor's email address is a student's |
| C2–C4 | 🟡 minor | uncited references, unverifiable reference, weak attribution |
| D3, F1–F3 | 🟡 minor | unverified dataset size, wording |

---

## A. Numbers that contradict the repository

### A1 🔴 Ingredient detection is overstated by 31 points

> *Table II:* Food & Ingredients — P 76.70, R 71.40, F1 74.80, **mAP50 74.10**
> *Conclusion:* "the food and ingredients detection model showed mAP@50 at 74.10%"

`docs/training_results/README.md` records, for the weights that are actually
deployed (`yolov11s_food_v2`, 104 classes, test split):

| metric | paper | **recorded** |
|---|---|---|
| mAP@50 | 74.10% | **43.04%** |
| mAP@50-95 | — | **32.28%** |
| precision | 76.70% | **49.60%** |
| recall | 71.40% | **43.64%** |

Not one of the four figures matches. This is the single most damaging error in
the paper: it is the headline result, it is repeated in the conclusion, and it
is contradicted by a file in the same project.

**Correction — use the recorded numbers**, and add the context that makes them
defensible rather than merely low: the 43.04% is a mean over **104 classes**, 24
of which have fewer than 10 test instances. Restricted to classes with 100+
instances the mean mAP@50-95 is **0.408**, and the dishes the product depends on
score far higher — noodles 0.90, Sambhar 0.79, vada sambhar 0.78, Medu Vada 0.72.
A mean over a long tail is not a measure of usefulness, and saying so is a
stronger paper than quoting a number that cannot be sourced.

**Updated 2026-12-05, and the correction is now firmer.** A clean retrain
(`notebooks/04_ingredients_clean.ipynb`, Roboflow v7 only, 31 menu classes plus
an `other_food` sink, split **grouped by source photo**) gives a third
independent figure, and it is lower still:

| measurement | mAP@50 | classes | split grouped? |
|---|---|---|---|
| paper's claim | **74.10%** | 104 | — |
| deployed model, own run | 43.04% | 104 | **no** |
| deployed model, re-scored on a grouped split | 29.98% | 24 shared | yes |
| clean rebuild, menu classes only | **32.80%** | 24 | yes |
| clean rebuild, including the sink | 32.15% | 32 | yes |

Every honest measurement lands near **30–33%**. The paper's 74.10% is roughly
**double** the best defensible figure and about 2.4× the properly-split one.
Quote 43.04% with its long-tail caveat if the 104-class model is the one being
described — it is the deployed weight and it was not replaced — but the paper
must not present it as a clean held-out score, for the reason in **D4** below.

### A2 🔴 The spillage score is stated three ways and reproduces as none of them

| source | mAP@50 |
|---|---|
| paper, Table II | 88.11% |
| `docs/training_results/README.md` | ≈ 98% |
| Phase 4 reproduction of those exact weights | **74.01%** |

The reproduction used the original split at the 768 the weights were trained
for. On that split **63 of 68 test images share a source photo with training**,
so even 74.01% is measuring memorisation. The published figure was almost
certainly the training loop's best-epoch validation score — a maximum over a
noisy sequence, biased upward by construction.

**Correction — quote the Phase 4 retrain**, which has a grouped 5-fold
cross-validation behind it:

| metric | value |
|---|---|
| mAP@50, all classes | **0.8395 ± 0.0557** (5 folds, range 0.745–0.910) |
| mAP@50, `spill` class | **0.9496 ± 0.0313** (range 0.904–0.981) |
| precision / recall | 0.8421 / 0.7640 |

Reporting 0.95 on the class that drives the decision, with the fold spread
shown, is both honest and stronger than an unsourced 0.88.

### A3 🟠 The package verifier is understated by 21 F1 points

The paper's best result is Standard Hybrid at F1 66.12%. The **shipped**
configuration (`backend/siamese/data/hybrid_config.json`, version 2) achieves:

| metric | paper's best | **shipped** |
|---|---|---|
| F1 (changed class) | 66.12% | **87.06%** |
| balanced accuracy | 66.90% | **79.90%** |
| ROC-AUC | 74.23% | **82.58%** |
| changed-condition recall | 79.60% | **84.80%** |

F1 is computed from the stored `changed_precision` 0.8945 and `changed_recall`
0.848. The paper describes a superseded version of this module and sells the
work short by a wide margin.

**Re-run and verified 2026-12-05.** The full pipeline (`step3_features.py` →
`step4_scores.py` → `step5_fit.py`) was re-executed on this machine from the
DINOv2 features up. It reproduced `hybrid_config.json` **byte-identical** and
left no tracked file changed, so the numbers above are not a stale artefact —
they are what the shipped code computes today.

### A3b 🟠 The paper has global and patch-based similarity inverted

The re-run prints each feature's standalone ROC-AUC under leave-one-order-out:

| method | paper's AUC | **measured AUC** |
|---|---|---|
| global similarity | 73.99% | **69.0%** |
| patch similarity | 68.86% | **83.8%** |
| patch worst-decile | not reported | **82.3%** |
| hybrid (all three) | 74.23% | **82.6%** |

The paper ranks global *above* patch-based and calls patch-based the weakest of
the four. The measurement is the reverse: patch similarity is the **strongest**
single feature by nearly 15 points, and global the weakest. The paper's §V-B
narrative and Table III therefore invert the central methodological finding —
that local patch evidence, not global embedding distance, is what detects a
tampered package.

Fitted weights confirm it: `patch_worst` +0.771, `patch_similarity` +0.725,
`global_similarity` +0.208. Global contributes least.

**One genuine lead, not a paper error:** patch similarity *alone* scores AUC
0.838, above the three-feature hybrid's 0.826. The combination may be mildly
overfitting on 10 orders, or global similarity may be adding noise. Worth an
ablation — dropping `global_similarity` is a one-line change — but the shipped
hybrid is chosen at a threshold that enforces ≥80% changed recall, which AUC
alone does not capture, so this is a question to test rather than a fix to apply.

### A4–A7 🟠 The package-verification protocol is described wrongly

| claim | paper | **actual** (`hybrid_config.json`, `cv_results.csv`) |
|---|---|---|
| CV method | "five-fold order-wise cross-validation" | **leave-one-order-out, 10 orders** |
| pairs | 450 | **350** (`pairs.csv` has 350 rows) |
| images | 100 | 100 ✅ correct |
| changed recall | 79.60% | **84.80%** |
| balanced accuracy | 65.30% | **79.90%** |

The CV error matters beyond bookkeeping: leave-one-order-out over 10 orders is a
**stronger** protocol than 5-fold, because no order contributes to both training
and evaluation. The paper describes a weaker experiment than the one that was run.

### A8 🟠 "Ten automated tests" — there are 284

> "In total, ten automated system level tests were done successfully."

`tests/` holds **284 test functions across 22 files**, including
`test_refund_invariants.py` (8), `test_ingredients_and_decisions.py` (33) and
`test_evidence_and_quality.py` (21). "Ten" may have been true when drafted; it
is not true of the system being described, and it understates the verification
effort by an order of magnitude.

---

## B. Internal contradictions

### B1 🟠 The abstract contradicts the table

> *Abstract:* "produced an **F1 score of 67.72%** and a changed condition recall of 79.60%"
> *Body:* "Cost-sensitive hybrid comparison got an **F1-score of 57.72%**"
> *Table III:* Cost-Sensitive Hybrid — F1 **57.72**

A reader comparing the abstract with Table III sees a 10-point discrepancy on
the paper's headline claim. Both are wrong against the shipped system (87.06%),
but the contradiction alone is disqualifying.

### B2 🟡 The abstract attributes the best F1 to the wrong method

The abstract presents one F1 alongside the cost-sensitive recall, implying the
cost-sensitive variant produced both. The body states the **standard** hybrid
had the highest F1 and the **cost-sensitive** variant traded F1 for recall. The
abstract conflates two methods into one result.

---

## C. Citations and references

### C1 🔴 Every in-text citation is broken

All six render as `[?]`: Terven, Reis, Du, Oquab, Ali, Yu. The `\cite` keys do
not match the bibliography. The reference list itself is complete and correctly
formatted, so this is a build problem — but as submitted the paper supports no
claim with a resolvable citation.

**Fix:** rebuild with the correct keys and confirm no `[?]` survives in the PDF.

### C2 🟡 Four references are never cited

`[3]` Cerezo (signature fraud), `[5]` Tyagi (image forgery), `[14]` Redmon
(YOLO), `[15]` Dosovitskiy (ViT) appear nowhere in the body. `[14]` and `[15]`
are worth *citing* rather than deleting — YOLO's origin belongs in §II-A, and
ViT belongs beside DINOv2 in §II-B. `[3]` and `[5]` are off-topic and should go.

### C3 🟡 Reference [8] could not be verified

> `[8] C. Yu, A. Agarwal, and H. Ma, "Who Ate the Lunch? A Belief Propagation Algorithm for Identifying Refund Hunters," 2026.`

No venue, no DOI, no arXiv identifier, and a web search returns nothing matching
the title or authors. It may exist on a platform the search does not index — but
it carries a substantive claim in §II-C and must be given a resolvable
identifier or removed.

### C4 🟡 Siamese networks are attributed to the wrong source

§II-B credits Du et al. (2024, *Information Dynamics and Applications*) for
Siamese networks for image recognition. The foundational references are
**Bromley et al. (1993)** and **Koch et al. (2015)**. Cite those for the method
and keep Du as a recent application if wanted.

---

## D. Claims the evidence does not support

### D1 🔴 The data-handling claim is false for spillage

> "Data augmentation was done only on the training datasets of the spillage
> detection and foreign-object detection datasets… while the validation and
> testing datasets remained the same."

Phase 4 Audit A grouped every image by its source photo (`<photo>_jpg.rf.<hash>`)
and found that **63 of 68 spillage test images (92.6%) share a source photo with
the training set**. Augmented copies of the same photograph sit on both sides of
the split, which means the split was made *after* augmentation.

This is the most serious scientific error in the paper. It is the difference
between a reported score and a measured one, and it is exactly what a reviewer
checks first. Foreign object is clean (0 of 266 crossing) and ingredients is
effectively clean (5 of 1,108).

**Correction:** state the leak, state that it was found and fixed, and report
the grouped-split numbers from A2. A paper that finds and corrects its own
leakage is more credible than one that never looked.

### D3 🟡 The 8,000-image figure is unverified

> "The food and ingredient detection dataset contains about 8,000 images and is
> used without any further data augmentation."

The audited Roboflow export holds **1,108** images; the current v7 export holds
**1,309**. 8,000 is plausible only if it counts the imported FoodSeg103 images,
which the paper never mentions — yet FoodSeg is why the deployed model has 104
classes rather than the base 53. Either substantiate the number and describe the
FoodSeg import, or correct it.

The spillage and foreign-object figures **are** correct: 262 → ~700 and 266 →
~692 after augmentation, both confirmed.

---

### D4 🔴 The ingredient split leaks too — the same defect as D1, found independently

> *Table II* presents the ingredient figures as held-out test results.

D1 established that 63 of 68 spillage test images share a source photo with
training, so the augmentation-only-on-training claim is false. The ingredient
model has **the same defect**, and it was found separately, by retraining with
the leak closed.

Roboflow v7 holds **1,309 images from 1,243 distinct source photos** — the
export multiplies each photo into variants. A split made per *image* puts
variants of one plate on both sides, so the model is tested on photos it
trained on. The deployed model's split was not grouped. The clean rebuild groups
on `stem.split(".rf.")[0]`, which keeps every variant of a photo on one side,
and scores **32.80%** where the ungrouped run reported **43.04%**.

The 11-point gap is the leak, not a worse model. Re-scoring the *deployed*
weights on the grouped split gives **29.98%** — the same neighbourhood — which
confirms it: both models are ~30% models, and one of them was measured on a
split that flattered it.

**Why this matters more than D1.** D1 affects one reported number. D4 affects
the paper's central claim to have evaluated on held-out data, and it now has two
independent instances. The honest framing is a methodological one: *augmented
exports must be split by source photo, and two of this paper's three detection
datasets were not.* Stated that way it is a contribution rather than an
embarrassment — it is the reason three retrain runs failed and the reason the
numbers moved.

**Correction:** report the grouped-split figures, state the grouping rule, and
describe the leak as a corrected methodological error rather than omitting it.

---

### D5 🟠 Counting is unreliable, and the paper claims a capability it does not have

> The system is presented as adjudicating *quantity shortage* complaints.

Measured on the clean rebuild, five classes that feed quantity refunds
undercount by half an item or more:

| class | images | presence recall | count bias |
|---|---|---|---|
| `medu vada` | 2 | 0.000 | −2.500 |
| `jalebi` | 1 | 0.000 | −1.000 |
| `kajukatli` | 1 | 0.000 | −1.000 |
| `paneer` | 20 | 0.150 | −1.000 |
| `roti` | 7 | 0.429 | −0.571 |

`paneer` is the serious one — 20 images, and delivered paneer is missed **85%**
of the time. An undercount on a counted class means the system tells a customer
an item was missing when it was delivered. The deployed weights are no better
(paneer AP@50 0.0481 against 0.0571), so this is a property of the task and the
dataset, not of a particular checkpoint.

The objects-vs-count-bias correlation is **−0.610**, improved from −0.957 before
the missing-annotation poisoning was fixed, but **not** eliminated — the residual
is ordinary class imbalance. (A note for whoever edits: notebook 4 prints "near
zero here means the poisoning is gone" at −0.610, which is wrong, and that
sentence should not be quoted.)

**Correction:** add a limitations paragraph. Ingredient *presence* is usable;
ingredient *counting* is not, at this dataset size, and ingredient verdicts
route to human review rather than auto-refunding. A paper that states this is
more credible than one that implies counting works.

---

## E. Author metadata

### E1 🟠 The supervisor's email is a student's

Dr. Ankita Nagmote is listed with `jeet25@somaiya.edu`, identical to Jeet
Patel's. A copy-paste slip, trivial to fix, and the kind of thing that is
noticed immediately.

---

## F. Wording

- **F1** §IV-C: "250 epochs for foreign objects **in the kitchen**" — stray phrase.
- **F2** §III/IV use future tense ("will be used", "The module will be evaluated")
  in a paper reporting completed work.
- **F3** §V-A: "their performances could not be compared directly on a unified
  dataset" is true but reads as an excuse; it belongs in Limitations.

---

## What to fix first

1. **A1 + D4 together** — the ingredient number is wrong *and* the split that
   produced it leaked. Fixing A1 alone would replace 74.10% with 43.04% and
   leave a figure that still cannot be called held-out. Report the grouped-split
   figure and state the grouping rule.
2. **D1** — the same leak in spillage. Now one instance of a pattern, not a
   one-off, so fix it in the same pass and describe it once, methodologically.
3. **C1** — rebuild the citations; all six in-text citations render `[?]`.
4. **B1** — resolve 67.72 vs 57.72.
5. **A3/A4** — update the package verifier to the shipped configuration; this
   one *improves* the paper by 21 F1 points.
6. **D5** — add the limitations paragraph on counting.

Items 1, 2 and 5 all pull in the same direction: the paper currently reports
one model better than it is, one worse than it is, and one with a protocol that
was not used. Correcting all three makes it both accurate and stronger.

### The honest version of the ingredient story

It is worth telling deliberately, because it is the most defensible thing in the
paper once corrected. Three retrain attempts failed. The cause was a staging
step that deleted the *boxes* of cut classes while copying **every image**, so
food that was no longer in the class set became implicit background and the
model learnt to suppress real detections. The signature was a −0.957 correlation
between objects-per-image and count bias. The fix was to relabel non-menu boxes
into an `other_food` sink instead of deleting them, with `assert boxes_in ==
boxes_out` making the mistake unrepeatable, and to group the split by source
photo.

The result was a model that scores **lower** (32.80% against 43.04%) and is
**better characterised**. A head-to-head on identical images put the two within
noise of each other — the new model wins the per-class mean by +0.028 and loses
the box-weighted mean by −0.019, because eight of 24 classes hold 16 of 243
boxes — so the deployed weights were kept under a fallback rule fixed in
advance.

A paper that reports this is stronger than one reporting 74.10%: it shows a
measurement protocol being corrected, with the number moving in the direction
that corrections usually move.
