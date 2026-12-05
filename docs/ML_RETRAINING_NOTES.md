# ML Retraining & Improvement Notes

**Purpose.** A standing work order for the ML phase, written to survive a gap of
weeks or months between sessions. Everything needed to retrain all four models
with improvements — bugs found, changes to make, the reasoning behind each, and
the checklist that must run *after* a retrain so the repo's published numbers
don't go stale.

Written 2026-12-01, after a full read of the model code and the recorded
results. Nothing here has been acted on yet — **this is the plan, not a
changelog.**

> **Prerequisite before any retraining work:** `ROBOFLOW_API_KEY` must be in
> hand, and the workspace `gauravs-workspace-askiq` accessible. The labelled
> datasets were deleted locally on 2026-12-01 as recoverable; they live as
> immutable Roboflow snapshots. See `PROJECT_REFERENCE.md` §10.

### Where every dataset is — confirmed 2026-12-01

Self-contained so this file is usable without opening another. **All three
Roboflow projects were confirmed accessible**, including foreign-object.

| Model | Dataset location | How to restore |
|---|---|---|
| Ingredients | Roboflow `gauravs-workspace-askiq/fraud-v2-gcy48` **v6** (1,896 imgs) | **scripted:** `python backend/ingredients_detect/dataset_tools/download_roboflow.py --project fraud-v2-gcy48 --version 6` |
| Ingredients (FoodSeg part) | HuggingFace FoodSeg103 (~6,900 imgs) | **scripted:** `download_foodseg.py` → `foodseg_to_yolo.py` → `build_merged_dataset.py` |
| Spillage | Roboflow `spill-mcspt` **v3** (680 imgs) | **manual** export (YOLOv8 format) → unzip into `data/spillage/` → `python backend/spillage_detect/dataset_tools/prepare_dataset.py` |
| Foreign object | Roboflow `insect-kuend` **v1** — ✅ confirmed present | **manual** export (YOLOv8 format) → unzip into `data/foreign_object/` → `python backend/foreign_object_detect/dataset_tools/prepare_dataset.py` |
| **Package tamper** | **`data/siamese/` — local only, 120 imgs, 10 orders** | 🔴 **none. Irreplaceable. Back it up off-machine.** |

> ⚠️ **`download_roboflow.py` only handles the ingredients dataset.** Its
> `--project` argument is restricted by `choices=list(KNOWN_PROJECTS)`, which
> contains only `fraud-v2-gcy48` and `fraud-bvvrn` — so passing `spill-mcspt`
> or `insect-kuend` is rejected by argparse, and `--out-dir` defaults to the
> ingredients directory anyway. Spillage and foreign-object are **manual
> downloads from the Roboflow UI** into the `RAW_DATASET_DIR` their configs
> define (`data/spillage/`, `data/foreign_object/`), which the `prepare_dataset.py`
> scripts then consume.
>
> Optional improvement: add both projects to `KNOWN_PROJECTS` with per-project
> output directories, so all three datasets restore with one script.

Exact workspace/project/version for each is also recorded in the committed
`data/<dataset>/data.yaml` files, which were deliberately kept during cleanup
for this reason.

---

## 0. Weights backup strategy — do this FIRST

**Decision: keep every old weight file. Never overwrite `best.pt` in place.**

This is correct and important. A retrain can easily score *worse* — it already
did once here (the 20-epoch mosaic-free fine-tune scored 0.3142 against 0.3228
and was correctly discarded). Without the old weights that comparison is
impossible and the regression is permanent.

Adopt this layout before touching anything:

```
backend/<model>_detect/
    best.pt                     <- the DEPLOYED weights, loaded by the adapter
    weights_archive/
        v1_104cls_20261009.pt   <- what best.pt was before each swap
        v1_104cls_20261009.md   <- metrics + args that produced it
        v2_25cls_2026xxxx.pt
        v2_25cls_2026xxxx.md
```

Rules:

1. **Before** replacing `best.pt`, copy it into `weights_archive/` with a dated,
   descriptive name.
2. Write a one-page `.md` beside each archived weight: dataset version, class
   count, epochs, imgsz, the metrics it scored, and why it was replaced or
   rejected. A weight file with no provenance is unusable in six months.
3. Each YOLO weight is ~18 MB. Three models × a few generations is well under
   100 MB — **cheap enough to commit to git.** Do commit them; "backup" that
   only exists on one laptop is not a backup.
4. If the archive ever grows past a few hundred MB, move it to Git LFS or a
   cloud bucket — but do not solve that problem before it exists.

**Rollback must stay trivial:** copy the archived file over `best.pt`, revert
the `model_version` string (§1.4), done. If rollback requires retraining, the
archive has failed at its only job.

---

## 1. Cross-cutting issues — all four models

### 1.1 Class-constrained inference is not implemented — highest value, near-zero cost

`backend/ai_adapters/ingredients_adapter.py` → `detect()`:

```python
results = self._model.predict(source=bgr, conf=conf, iou=iou, imgsz=imgsz, verbose=False)
```

This runs **full 104-class inference** and filters afterwards. But by the time a
complaint is being verified, the system **already knows exactly which classes
could legitimately appear** — the order's expected ingredient mappings plus the
customer's exclusions.

Ultralytics accepts a `classes=` argument that restricts detection to a subset:

```python
allowed_ids = [name_to_id[c] for c in (expected_classes | excluded_classes)]
results = self._model.predict(..., classes=allowed_ids)
```

**Why this matters more than it looks:** with 104 classes, ~80 of which are
irrelevant to any given order, every false positive from those 80 competes with
real detections and can suppress them through NMS or simply pollute the counts.
Constraining the output raises effective precision **without retraining
anything**.

Do this *before* judging whether the model needs retraining at all — it may
move product behaviour more than a retrain would.

> Caveat to verify: confirm `classes=` filters *before* NMS rather than after in
> the installed Ultralytics version. If it only post-filters, implement the
> filter manually on `result.boxes` — the benefit then comes from the count
> cleanup rather than NMS, which is still worth having.

### 1.2 Detector confidence is hardcoded, contradicting the design

`detect(conf: float = 0.25, iou: float = 0.45, imgsz: int = 768)` — these are
Python defaults. But `COMPLAINT_SYSTEM_DESIGN.md` §9 states all thresholds come
from `application_settings`, and `decision_engine.py` correctly reads
`CONFIDENCE_THRESHOLD_HIGH`.

So there are **two confidence concepts** and only one is configurable:

| | What it is | Configurable? |
|---|---|---|
| `conf=0.25` | detector box-acceptance floor | ❌ hardcoded |
| `confidence_threshold_high` 0.65 | decision-engine verdict floor | ✅ admin setting |

The detector floor is the one that decides whether an ingredient is *counted at
all*, so it directly drives missing-item findings. Move it into
`settings_service.DEFAULTS` and read it per call. This is the exact class of bug
the design doc already called out once ("`decision_engine.py` currently
hardcodes 0.35/0.65 and ignores these rows") — it was fixed in the engine and
missed in the adapter.

### 1.3 Confirm training and inference image size agree

Inference uses `imgsz=768`. Verify against
`docs/training_results/ingredients_yolov11s_food_v2/args.yaml` that training
also used 768. A mismatch silently costs accuracy and is invisible in the
metrics, because `evaluate.py` and `predict.py` may not share the value.

Apply the same check to spillage and foreign-object.

### 1.4 Model version strings must be bumped on every retrain

Hardcoded in each adapter:

```python
# ingredients_adapter.py
def model_version(self) -> str: return "yolov11s_104cls_v1"
```

These are written into `model_inference_results` rows for every complaint. If
the weights change and the string doesn't, **the audit trail silently lies** —
an admin reviewing an old complaint cannot tell which model produced it, which
defeats the purpose of recording the version at all.

Make bumping this part of the retrain checklist (§6). Better: derive it from a
small `metadata.json` written beside `best.pt` at training time, so it cannot
drift.

### 1.5 Domain gap: stock images in, phone photos out

Training data is largely stock/web imagery. Production input is a phone photo of
delivered food in a customer's kitchen — different lighting, angles, occlusion,
motion blur, plastic containers, steam on the lens.

**If adding data, add this kind**, not more stock images. 200 phone photos of
real delivered food are worth more than 2,000 scraped ones. This is also the
cheapest way to improve real-world behaviour without touching architecture.

### 1.6 No CPU inference latency measurement

Hosting will run on CPU. Nothing currently records how long each model takes
there, yet the capture-token window and the customer-facing spinner both depend
on it. Measure per-model CPU latency and record it in
`docs/training_results/`. This is also a prerequisite for the timer bug in §5.4.

---

## 2. Ingredients detector — the big one

**Current:** YOLOv11s @768px, 104 classes, ~8,800 images, 106 epochs
(early-stopped). mAP@50 **0.430**, mAP@50-95 **0.323**, P 0.496, R 0.436.

### 2.1 mAP is the wrong metric — build the right ones before retraining

This is the single most important item in this file. Three reasons mAP@50-95
misrepresents this system:

1. **It averages IoU thresholds up to 0.95.** For food — scattered garnish,
   overlapping gulab jamun, a pile of noodles — the "correct" box is ambiguous
   between two *human* annotators. A large part of the penalty is for failing to
   reproduce an arbitrary boundary.
2. **It is macro-averaged over 104 classes, 24 of which have <10 test
   instances.** Those 24 contribute ~23% of the final number while representing
   almost no real traffic, and one hit or miss swings each by tens of points.
3. **The decision engine never consumes a bounding box.** It consumes a
   *multiset of class counts with a 15% tolerance*. A 60% IoU box and a 95% IoU
   box produce byte-identical product behaviour.

**Build these three metrics instead** (they also close the "no evals" gap for
AI-engineer interviews):

| Metric | Definition | Why |
|---|---|---|
| **Per-class presence recall** | given class X genuinely present, did we detect ≥1 instance at the production `conf`? | this is exactly what the absence rule depends on |
| **Count-within-tolerance accuracy** | fraction of `COUNTED` ingredients where `abs(detected − actual) <= count_tolerance(expected)` | literally the predicate `menu_service.count_tolerance` evaluates |
| **End-to-end decision accuracy** | on N labelled scenarios (photo + order + ground-truth verdict), how often does the full pipeline reach the correct outcome? | the only number that measures the product |

For the third, assemble **60–100 scenarios** and report a confusion matrix over
`APPROVED / REJECTED / GOODWILL / INCONCLUSIVE / ESCALATED`. This is the number
to put in the paper and the resume, and the one nobody can argue with.

> Keep publishing mAP too, with its caveats — removing it would look evasive.
> The argument is "mAP is not operative here", not "mAP is inconvenient".

### 2.2 Cut the class count: 104 → ~25

The evidence that the FoodSeg merge did not pay is already in the repo:

| Origin | mAP@50-95 |
|---|---|
| Hand-labelled Roboflow classes | **0.345** |
| Imported FoodSeg103 classes | **0.301** |

~6,900 weakly-labelled images were added to buy coverage of classes **no menu
item maps to**. They drag the macro average down *and* generate false positives
that compete with real detections.

**The selection criterion is product relevance, not instance count.** Run this
first:

```sql
SELECT DISTINCT detector_class FROM menu_item_detection_mappings;
```

That is the set of classes the system can ever be asked about. Everything else
is noise regardless of how many images it has. Expect ~20–25 classes.

Then, in order:

1. Keep only classes that appear in `menu_item_detection_mappings`, plus any
   marked removable/excludable.
2. Of those survivors, drop any with **<50 training instances** — too few to
   learn. (Note: the "<10 instances" figure in the current results is a **test**
   count; that's a *measurement* problem, §2.3. The training count is the
   *model* problem. Don't conflate them.)
3. Rebuild `data.yaml` with the reduced class list and **remap all label ids**.
   `rebuild_class_mapping.py` and `fix_labels.py` already exist for this — reuse
   them rather than writing new remapping code.

**Side benefit:** ~25 classes and ~2,000 images retrains in roughly **1.5–3
hours** instead of 8.2, which fits inside a single Kaggle session.

### 2.3 Rebuild the test split so the metric is trustworthy

24 classes with <10 test instances is why the headline number is noisy. After
the class cut, rebalance so **every retained class has ≥50 test instances**.

This improves no model at all — it makes the measurement believable, which is
what's actually missing. Do it *before* retraining, so the before/after
comparison is meaningful.

### 2.4 Audit the FoodSeg polygon → box conversion

`foodseg_to_yolo.py` converts segmentation masks to bounding boxes. Two failure
modes to check on a sample of ~50 converted labels:

- A mask covering several disjoint instances of one class may collapse into one
  giant box spanning them all — which destroys *counting*, and counting is what
  this product does.
- Background-class or ambiguous regions may convert into boxes labelled as food.

If any FoodSeg classes survive the §2.2 cut, this audit is mandatory. If none
do, skip it and drop the FoodSeg pipeline entirely.

### 2.5 Class imbalance

Largest classes reported at ~2,279 instances (`bread`) against classes in single
digits. After the cut, check the remaining distribution and consider
Ultralytics' class weighting or targeted oversampling if the spread is still
beyond roughly 10:1.

### 2.6 Do not repeat the mosaic-free fine-tune

Already tried: 20 epochs, mosaic disabled → **0.3142**, worse than 0.3228.
Recorded so it isn't retried. If augmentation is revisited, change something
else (e.g. `copy_paste` for small countable items, or `mixup=0`), and keep
treating the original weights as the baseline to beat.

### 2.7 Consider a two-stage approach only if §1.1 is insufficient

Dish-level classifier → then ingredient detection constrained to that dish's
expected classes. But §1.1 achieves most of this benefit for free, because the
order already tells you the dish. **Try §1.1 first** and only build two-stage if
measurements justify it.

---

## 3. Spillage detector — verify before trusting

**Current:** YOLOv11s, 2 classes (`neat`/`spill`), 680 images stratified
544/68/68. mAP@50 ≈ **0.98**.

### 3.1 🔴 Split leakage is CONFIRMED — and the fix is already written elsewhere in this repo

This is no longer a suspicion. **The codebase already diagnoses it**, in the
docstring of `backend/foreign_object_detect/dataset_tools/prepare_dataset.py`:

> *"The export is augmented: Roboflow writes several copies of every training
> photo (flipped, rotated, recoloured...) named `<photo>_jpg.rf.<hash>.jpg`.
> Pooling and re-splitting those files one by one — **what spillage's
> prepare_dataset.py does** — would put a photo in train and its flipped copy in
> test, and **the test score would then measure memory instead of detection**."*

So: when the foreign-object pipeline was built, this exact bug was identified in
the spillage pipeline, the correct approach was implemented for foreign-object,
and **it was never back-ported to spillage.** The 0.98 mAP is very likely
measuring memorisation.

**The fix already exists — port it, don't invent it.** The foreign-object script
groups files by the photo they came from (the name before `.rf.`) and splits
whole *photos* 80/10/10:

- train keeps every augmented copy of its photos — that is what augmentation is for
- valid and test keep **one** image per photo, preferring one that sat in
  Roboflow's own valid/test split (Roboflow only augments train, so those are
  untouched originals)
- stratified on classes present, and seeded, so every machine reproduces it

**Steps:**

1. Port the grouping logic from `foreign_object_detect/dataset_tools/prepare_dataset.py`
   into `spillage_detect/dataset_tools/prepare_dataset.py`.
2. Re-download `spill-mcspt` v3, re-split with the fixed script.
3. Re-evaluate. **Expect the honest number to be materially lower than 0.98.**
4. Optionally confirm the old split was leaking: perceptual-hash
   (`imagehash.phash`) every image across the old splits and look for
   near-duplicate pairs crossing a split boundary.

A credible 0.85 is worth far more than a 0.98 nobody believes — and "I found
this myself in my own pipeline and fixed it" is a genuinely strong interview
story. **Do not quote 0.98 anywhere until this is redone.** It is already
flagged as provisional in `README.md` and `PROJECT_REFERENCE.md`.

> **Also check the ingredients pipeline for the same bug.** `fraud-v2-gcy48` is
> a Roboflow export too, so it may carry augmented copies. Whether
> `build_merged_dataset.py` / the Roboflow-provided split groups by source photo
> is unverified — if it doesn't, mAP 0.43 may *also* be optimistic. This is the
> single highest-priority verification in this file.

### 3.2 Test set is too small regardless

68 images gives a confidence interval wide enough to make 0.98 and 0.90
indistinguishable. Grow the test split, or report k-fold cross-validation
instead of a single split.

### 3.3 Consider spill severity, not just binary

The decision engine currently refunds on a binary `spill_detected`, and refunds
the **whole order** (see §5.1). A `minor`/`major` distinction would let spillage
use proportional refunds the way missing items already do. This is a
data-labelling change, so decide before re-labelling, not after.

---

## 4. Foreign object detector — the biggest gap in the project

**Current:** YOLOv11s, 3 classes (`safe_food` / `insect` / `foreign_object`).

### 4.1 🔴 There are NO recorded metrics for this model. At all.

`docs/training_results/README.md` records ingredients and spillage. Foreign
object appears nowhere — no mAP, no per-class numbers, no confusion matrix, no
`args.yaml`.

This is the **highest-stakes model in the system**: a confirmed foreign object
triggers an immediate **full-order refund** on food-safety grounds, bypassing
the trust ledger entirely (and correctly so). The model with the most financial
authority has the least evidence behind it.

**Action:** re-download the dataset, run `foreign_object_detect/evaluate.py`,
and record the results exactly as the other two models are recorded. Do this
**before** any retraining — a baseline is needed to know whether a retrain
helped.

If the numbers turn out weak, that is important to know, because the engine
currently treats this detector as reliable enough to pay out on without a trust
check.

### 4.2 The training data is missing locally — but recoverable (confirmed)

`data/foreign_object/` contains only `data.yaml` and the Roboflow READMEs —
**zero images, zero labels**. The trained `best.pt` exists; the data that
produced it does not. This happened before 2026-12-01 (likely when moving off
the Windows training machine) and is unrelated to the cleanup.

**Recovery confirmed available:** Roboflow
`gauravs-workspace-askiq/insect-kuend` **v1**, per
`data/foreign_object/data.yaml`. Access was verified on 2026-12-01, so this is
a restore step, not a risk.

This one is a **manual** download — `download_roboflow.py` is ingredients-only
(see the data table at the top of this file):

1. Export `insect-kuend` v1 from the Roboflow UI in **YOLOv8** format.
2. Unzip into `data/foreign_object/` (its `RAW_DATASET_DIR`), keeping the
   existing `data.yaml` or letting the export overwrite it.
3. `python backend/foreign_object_detect/dataset_tools/prepare_dataset.py --dry-run`
   then without `--dry-run` → writes `data/foreign_object_prepared/`.

Do this first in §4, because §4.1 (baselining the model) depends on it.

**Good news:** this pipeline's `prepare_dataset.py` already handles augmented
copies correctly (it is the script spillage's should be ported from — §3.1), so
this model's split is **not** expected to be leaking.

### 4.3 Class semantics are worth re-examining

`safe_food` as a detection class is doing double duty — it's the *absence* of a
problem expressed as a positive detection. `decision_engine._foreign_object()`
relies on `safe_confidence >= conf_high` to actively **reject** a claim, which
means a rejection depends on positively detecting "safe food".

That's a reasonable design (it avoids the absence problem), but it means
`safe_food` recall directly controls false rejections of honest complaints.
Measure that class specifically — its recall matters more than overall mAP here.

### 4.4 Dataset size is unknown

Worth recording once re-downloaded. If it is on the order of the spillage set
(~680), apply the same leakage check from §3.1.

---

## 5. Package tamper verifier — best return on time in the whole project

**Current:** DINOv2 ViT-B/14 @448px, frozen features + logistic regression on 3
similarity features. LOO-CV over **10 orders / 350 pairs**: AUC **0.826**,
changed-recall **0.848**, same-recall **0.750**, changed-precision 0.895.

### 5.1 Shoot 30 more orders → 40 total

**This is the highest value-per-hour task in the project.** Reasons:

- It is the **novel contribution** and the **least validated** component. AUC
  0.826 on 10 orders is a pilot study; the same AUC on 40 orders is a result.
- It needs **no GPU and no labelling** — the label is just "sealed" vs
  "tampered", known at capture time.
- It is purely mechanical: pack a bag, photograph sealed from ~12 angles,
  open/tamper, photograph again.
- 40 orders ≈ **1,400 pairs**, and leave-one-order-out CV becomes genuinely
  persuasive.
- The refit runs in **5–15 minutes on the Mac** (`docs/RETRAIN.md` Part 2). No
  college PC, no Kaggle, no holidays blocking it.

### 5.2 Fix the background bias while shooting

Every existing photo was shot on the same bedsheet — the design doc mentions
this when explaining why moiré detection was rejected. A single background means
the model may be keying on it.

When shooting the new 30: **vary background, lighting and surface.** Kitchen
counter, table, floor, doorstep, daylight, indoor lamp, phone flash. This
matters more than the raw count, because production photos are taken wherever
the customer happens to be standing.

### 5.3 same-recall 0.750 is the weak number, and it has a product cost

changed-recall 0.848 is good and deliberately prioritised. But same-recall 0.750
means **1 in 4 intact packages is flagged as changed** — and per
`decision_engine._packaging()`, `IN_TRANSIT` attribution triggers
`APPROVED` + full refund + a courier penalty of **−18**.

So a false alarm here does not merely "cost a review" as the threshold rationale
assumes — **it pays out money and penalises an innocent courier.** That
reasoning should be revisited once more data exists, and the threshold
re-tuned with the courier penalty explicitly in the loss.

Worth considering: route a `tampering_detected` result with marginal confidence
to `ESCALATED` rather than `APPROVED`, so the courier penalty always has either
strong evidence or a human behind it.

### 5.4 Capture window vs. cold-start latency

The capture token expires after the configured window (default 30s). On a cold
start DINOv2 downloads ~350 MB from `torch.hub`. If the token clock starts
before the model is ready, an honest customer gets
`CLOSED / TIMER_EXPIRED` and **−2** for a system delay.

Verify the token clock starts only once the camera is live and models are warm.
Consider a warm-up call at application startup so the first real complaint never
pays the download cost. Related to §1.6.

### 5.5 Add distractor negatives to harden the scene-consistency floor

The floor (0.20) separates "moderate drop = tampering" from "catastrophic drop =
unrelated photo". It is currently tuned without explicit hard negatives.

While shooting the new orders, capture some **deliberate distractors**: a
*different* package on the *same* background, and the same package in a
*different* location. These are the cases where the floor is actually hard, and
they let the threshold be fitted rather than guessed.

### 5.6 Keep the LOO-by-order protocol — it is correct

Splitting by *pair* would leak the same package between train and test and
inflate everything. `step5_fit.py` does this correctly. **Do not "improve" it
into a random pair split.** Noted here because it is a tempting and
catastrophic mistake.

### 5.7 Bump `hybrid_config.json` version on refit

`package_verifier.py` deliberately refuses a config whose feature set doesn't
match the code (`"version": 2`). Good design — preserve it. On refit, bump the
version and confirm the app's readiness check still behaves.

---

## 6. Post-retrain checklist — MANDATORY, run every time

A retrain that doesn't update the repo's published numbers makes the
documentation lie, which is exactly how `IMPLEMENTATION_STATUS.md` became
worthless and had to be deleted.

- [ ] Archive the previous `best.pt` into `weights_archive/` with its metrics
      sidecar (§0)
- [ ] Bump `model_version` in the adapter (§1.4)
- [ ] ⚠️ **Ingredients only — regenerate
      `backend/ingredients_detect/classes.yaml` in the same commit as the new
      weights.** The index in that file *is* the class id, so if the class set
      changes (and §2 plans to drop the classes with under 10 instances, which
      changes it) a stale file silently remaps every ingredient mapping already
      stored in the database: a dish mapped to "cheese" starts meaning
      whatever now sits at that index. Nothing fails loudly.

      ```bash
      python -c "from backend.services import detector_classes as d; \
                 print(d.verify_against_weights())"
      ```

      `matches: True` is the only acceptable result. **Dropping classes also
      requires a data migration** for existing `menu_item_detection_mappings`
      rows that point at a removed class — decide whether to delete those
      mappings or block the retrain until the menu is re-mapped.

      *Context:* this file exists because the class list used to be read from
      `data/ingredients_merged/data.yaml`, which `.gitignore` excludes as a
      generated artifact. Deleting the merged dataset on 2026-12-01 to reclaim
      disk took the class list with it and broke 12 tests plus all menu
      mapping. Recovered 2026-12-02 from the names embedded in `best.pt`. Do
      not point the backend back at a path under `data/`.
- [ ] Run `evaluate.py` on the **test** split and capture full output
- [ ] Copy `results.csv`, `results.png`, `confusion_matrix.png`, `args.yaml`
      into `docs/training_results/<model>_<run>/`
- [ ] Record the new task-level metrics from §2.1, not only mAP
- [ ] Measure CPU inference latency (§1.6)
- [ ] Update the results tables in **`README.md`** and
      **`docs/PROJECT_REFERENCE.md`** §5 — both, they duplicate the numbers
- [ ] Update `docs/training_results/README.md`
- [ ] Re-run `pytest -q` — `test_complaints_ai.py` does real inference and class
      changes will break the detector-class fixtures
- [ ] If classes changed: re-seed, because `menu_item_detection_mappings` rows
      reference class names that may no longer exist
- [ ] Update `/system/detector-classes` consumers — the restaurant ingredient
      picker is populated from the model's class list
- [ ] Confirm the old weights still roll back cleanly

### ⚠️ Class reduction has a blast radius beyond the model

Dropping 104 → ~25 classes breaks things outside ML:

- `menu_item_detection_mappings` rows pointing at removed classes
- The restaurant ingredient picker (constrained to detectable classes)
- Seeded dishes and their ingredient mappings
- `tests/test_ingredients_and_decisions.py` fixtures
- `backend/services/detector_classes.py`

Plan a migration for these in the same change, or the app will reference classes
the model no longer knows.

---

## 7. Retraining logistics

### Where to train

| Option | Verdict |
|---|---|
| **Kaggle** | **Recommended.** 30 GPU-hours/week free, P100 or 2×T4, 12h sessions, more stable than Colab. Pull data straight from Roboflow via API — no upload from the Mac |
| Colab free | Works (T4) but disconnects, and the 12h ceiling is unreliable for long runs |
| Mac (MPS) | 4–6× slower than a T4. **Fine for the siamese refit (no GPU needed at all)**, painful for YOLO |
| College PC | No longer required for any of this |

After the §2.2 class cut, the ingredients run should fit in one Kaggle session.

### Suggested order of work

1. **§0** — weights archive in place
2. **§4.2** — restore all three datasets from Roboflow (foreign-object first)
3. **§3.1 — the leakage audit. DO THIS BEFORE ANYTHING ELSE MEASURABLE.**
   Spillage is confirmed leaking; the ingredients pipeline is unverified. Both
   headline numbers in the README depend on the answer, so every other metric
   is provisional until this is settled. Fixing it may *lower* the published
   numbers — that is the correct outcome, not a setback.
4. **§4.1** — baseline the foreign-object model (it has none), on a split
   already known to be clean
5. **§1.1 + §1.2** — class-constrained inference and configurable confidence,
   **no retraining** — measure the product impact first
6. **§2.1** — build the task-level metrics; re-measure the *existing* model
7. **§2.2 + §2.3** — class cut, test-split rebuild, retrain on Kaggle
8. **§5.1 + §5.2** — shoot 30 orders, refit on the Mac (no GPU needed)
9. **§6** — post-retrain checklist, for each model touched

Steps 5 and 6 may show the models are adequate and the metric was the problem.
**That outcome is a result, not a disappointment** — and it is cheaper to
discover before spending GPU hours.

Step 3 is placed first for a reason: retraining on a leaking split produces a
number that cannot be compared to anything, so every GPU hour spent before it
is wasted.

### Note for the paper

The paper is submitted but revisable. The strongest revision is reframing around
task-level metrics (§2.1) plus **data scarcity as the thesis** rather than the
excuse: *"how do you build trustworthy automated adjudication when no suitable
dataset exists and your detectors are weak?"* The absence rule, the three-photo
chain, the trust ledger and the single human route are all answers to that
question. That reframe turns the project's biggest weakness into its
contribution.

---

## 8. Quick index of concrete bugs found

| # | Where | Issue | Severity | Fix |
|---|---|---|---|---|
| 1 | `prepare_dataset.py` (spillage) | **split leakage CONFIRMED** by the foreign-object script's own docstring — augmented copies of one photo span train and test. mAP 0.98 likely measures memorisation | 🔴 **critical** | §3.1 — port the grouping logic that already exists in the foreign-object script |
| 2 | ingredients pipeline | **same leakage unverified** — `fraud-v2-gcy48` is also a Roboflow export. If it leaks, mAP 0.43 is also optimistic | 🔴 **critical** | §3.1 note — verify first, before any retraining |
| 3 | `ingredients_adapter.detect()` | full 104-class inference; `classes=` never passed, though the order already names the valid classes | **high** — free precision | §1.1 |
| 4 | `docs/training_results/` | foreign-object model has **no recorded metrics at all**, yet it has the most financial authority | **high** | §4.1 |
| 5 | `data/foreign_object/` | training data missing locally (recoverable — confirmed on Roboflow) | **high** | §4.2 |
| 6 | `ingredients_adapter.detect()` | `conf=0.25` hardcoded, contradicts design §9 which says thresholds are admin settings | medium | §1.2 |
| 7 | all adapters | `model_version` hardcoded; audit trail silently lies after a retrain | medium | §1.4 |
| 8 | verifier threshold rationale | `same_recall 0.75` → 1 in 4 intact packages flagged; that path pays a full refund **and** docks the courier −18, so a false alarm is not "just a review" | medium | §5.3 |
| 9 | capture token | may start before the DINOv2 cold-start download finishes → unfair `TIMER_EXPIRED` and −2 | medium | §5.4 |
| 10 | `data/siamese/` | single background (bedsheet) across all 120 images → possible background bias | medium | §5.2 |
| 11 | `download_roboflow.py` | only handles ingredients; `KNOWN_PROJECTS` excludes `spill-mcspt` and `insect-kuend`, so two of three datasets restore manually | low | data table at top |
| 12 | all models | training/inference `imgsz` agreement unverified | low | §1.3 |
| 13 | all models | no CPU inference latency measured; hosting needs it | low | §1.6 |

---

---

## 9. Phase 4 execution — added 2026-12-05

This file is the *spec*. The execution of it lives in three places:

| document | role |
|---|---|
| `CLASS_SET_DECISION.md` | all 104 classes with a keep/remove/merge recommendation, the counts Notebook 0 fills in, and the rules that constrain the choice. **Supersedes §2.2's "104 → ~25 by product relevance"**, which was written before it was known that the DB stores class *names* and that the labelling is deliberately hierarchical |
| `KAGGLE_SETUP.md` | the runbook: secrets, PAT scope, commit runs vs interactive, notebook order, weights handoff |
| `notebooks/00_audit_no_training.ipynb` | the audits that gate everything measurable: split leakage (§3.1), class counts (§2.2), dish→component co-occurrence (**new, not in this spec**), the FoodSeg merge gate (§2.4), image size (§1.3), grouped folds (§3.2) |

Three corrections to this spec, found by reading the code on 2026-12-05:

1. **§6's class-reduction migration warning is overstated.**
   `menu_item_detection_mappings.expected_ingredient_or_class` is a
   `String(100)` **name**, not an index. A dropped class fails
   `detector_classes.is_valid_class()` loudly; it does not silently remap. The
   constraint is "every name in use must survive", not "indices must not move".
2. **Bug #2 (ingredients leakage) is probably a non-issue.**
   `build_merged_dataset.py` uses `copy_base_split()`, which copies each
   Roboflow split across *unchanged* — it never pools and re-splits. Notebook 0
   Audit A proves or disproves it. If clean, mAP 0.43 is a usable baseline.
3. **§1.3 (imgsz) is not "low" severity.** The Roboflow exports were
   pre-resized by a **stretch** to 640×640 (ingredients, spillage) and 512×512
   (foreign object), yet training and inference both run at 768. That is ~44%
   wasted compute on upsampled pixels, plus a stretch-vs-letterbox geometry
   mismatch between training and production that nothing has measured.

One addition with no counterpart in this spec, and possibly the largest lever:
**the hierarchical labelling consistency check** (Notebook 0 Audit C). A dish
gets its own box *and* its components get theirs. If components are only
labelled on some dish images, the model is trained on contradictory supervision
and learns to suppress the component detections the absence rule depends on —
producing false `MISSING` findings on honest orders. If that co-occurrence rate
comes back low, re-annotation beats retraining.

---

*Cross-references: `PROJECT_REFERENCE.md` §5 (current metrics) and §10
(datasets/recoverability) · `COMPLAINT_SYSTEM_DESIGN.md` §6 (absence rule,
tolerance), §9 (settings), §16 (open risks) · `TRAINING.md` (full runbook) ·
`RETRAIN.md` Part 2 (verifier refit).*


### 9.4 What Notebook 1 actually measured (2026-12-04)

Three corrections and one reprieve, all from the first valid baseline.

**The evaluation resolution was wrong on the first pass.** Both deployed models
were trained at `imgsz=768`; scoring them at the data's native 640/512 is a
resolution shift they never saw, and it penalises small objects hardest. The
rule: **score existing weights at the resolution they were trained at; use
native resolution only for new training runs.** The first run's numbers were
depressed by this and were re-taken.

**"Train at native resolution" is too simple a rule.** Foreign object, same
weights, three evaluation resolutions:

| imgsz | mAP@50 | mAP@50-95 | precision | recall |
|---|---|---|---|---|
| 512 (native) | 0.528 | 0.282 | 0.465 | 0.571 |
| 640 | **0.588** | 0.311 | 0.570 | 0.580 |
| 768 | 0.586 | **0.327** | **0.850** | 0.519 |

Native is the *worst* of the three. For small objects a larger `imgsz` buys a
finer detection grid, and that outweighs the wasted upsampled pixels. §1.3 is
amended accordingly: resolution is a measured parameter per model, not a
derivation from the export size.

**The published spillage 0.98 does not reproduce.** On the old leaking split,
at its own training resolution, the deployed model scores **0.7401** — and 63 of
those 68 test images share a source photo with training. The 0.98 was almost
certainly the training loop's best-epoch validation mAP, which is a maximum over
a noisy sequence and biased upward by construction. Any writeup should quote
0.98 only as the number being retired.

**The reprieve: the foreign-object decision path is safe.** `foreign_object`
scores mAP@50 0.16, which looks fatal, but the decision engine's behaviour on 16
genuinely contaminated photos is:

| verdict | n | |
|---|---|---|
| APPROVED, full refund | 7 | 44% |
| ESCALATED | 6 | 38% |
| MANUAL_REVIEW | 3 | 19% |
| REJECTED, fault=CUSTOMER | **0** | **0%** |

`safe_confidence` is **0.000 on every contaminated photo** — the model never
asserts "safe" when something is present, so branch 3 of `_foreign_object()`
never fires against an honest complaint. Detector mAP and decision quality are
not the same measurement, and this project should report both.

**Still unmeasured: the fraud direction.** The ladder above covers honest
complaints only. The converse — a claim with no contaminant actually present —
risks false `APPROVED`, which is the expensive error for a fraud system and has
never been tested.

**`confidence_threshold_high` is badly placed.** Of 16 contaminated photos, five
sit within ±0.03 of the 0.65 boundary (0.628, 0.633, 0.653, 0.659, 0.664). The
threshold is parked in the densest part of the confidence distribution, which
maximises its sensitivity to noise. 0.60 yields 9 auto-approvals, 0.70 yields 4.

---

## 10. Why three ingredient runs failed, and the decision (2026-12-05)

Runs at 640 (0.2847), 130 epochs (plateaued below 0.30) and 768 (0.20 at epoch
22, abandoned) all failed the same way. Resolution and class count were both
dead ends. The cause was label handling.

### 10.1 The defect

`notebooks/03_ingredients.ipynb`, staging loop:

```python
lines = remap(lbl)
shutil.copy2(img, DS/split/"images"/img.name)      # unconditional
(DS/split/"labels"/f"{img.stem}.txt").write_text("\n".join(lines))
```

Cutting 104 classes to 52 deleted the *boxes* of unwanted classes and copied
**every image** in regardless. An image of `[potato, rice]` became `[rice]`:
the potato is still in the pixels with no box on it. YOLO reads unlabelled
pixels as background, so the model was trained to **suppress detections on food
it can plainly see** — not only on the cut classes, but globally, because the
gradient says "nothing here". Images whose classes were all cut became empty
label files: a full plate taught as pure background.

**The evidence was already measured and was misread.** §9.4 recorded
`correlation(objects-per-image, count bias) = -0.957` and attributed it to the
class set. It is this: more objects per image means a higher chance at least one
was cut, so more poisoning. That correlation is the defect's signature.

`03b_ingredients_768.ipynb` was generated from the same code and carries the
same defect. Both are superseded by `04_ingredients_clean.ipynb`.

### 10.2 Two further defects, both from the FoodSeg merge

Flagged in §2.4 before any of this was measured:

- FoodSeg103 is a **segmentation** set with its own 103-class vocabulary.
  Unioning it with a detection set produces unlabelled positives in both
  directions — the same poisoning, arising independently of §10.1.
- Its polygon→box conversion can collapse several disjoint instances of one
  class into one giant box, which destroys **counting**. Counting is what this
  product does.

Two sources with different vocabularies cannot be naively unioned for
detection. This is very likely why the deployed 104-class model stops at 0.43.

### 10.3 The decision: one source, one vocabulary, nothing dropped

Of the three options considered — base only / union both / cherry-pick
overlapping FoodSeg images — the third is the trap. Taking a FoodSeg image for
its `chicken` box also takes whatever else it contains under FoodSeg's
vocabulary; any object outside the keep set is an unlabelled positive again.
It also mixes two annotation conventions for the same class, which teaches
inconsistent box regression.

**Chosen: Roboflow v7 only, hand-labelled, FoodSeg dropped entirely.**

And the fix that makes dropping classes safe at all: **no box is deleted and no
image is deleted.** Every object outside the 31 menu classes is relabelled into
a single `other_food` sink, so every pixel of food keeps a label and nothing
becomes an implicit negative. The sink is excluded from the reported average and
ignored by the adapter at inference.

| | notebooks 3 / 3b | notebook 4 |
|---|---|---|
| source | v7 + FoodSeg | **v7 only** |
| unwanted classes | boxes deleted | **relabelled `other_food`** |
| unlabelled positives | many | **zero** (asserted: boxes in == boxes out) |
| classes | 52 | **31 menu + 1 sink** |
| imgsz | 640, then 768 | **640** |
| augmentation | Roboflow static copies | **Ultralytics per-epoch** |

The class set is read from `demo_catalog` at runtime, not typed into the
notebook, so it cannot drift from the menu the system serves. It resolves to 31
classes, 14 of them dish-level primaries.

`imgsz 640` is not a preference: the v7 export caps the long side at 640
("Fit within"), so training at 768 upscales by interpolation, adds no detail and
shifts the object-scale distribution. The 768 run tracking *below* the 640 run
at matched epochs is that prediction confirming itself. The deployed model was
also trained at 768 on similarly capped exports, so its resolution was never an
advantage either.

### 10.4 The fallback, unchanged

If notebook 4 does not beat the deployed model on the §8 head-to-head — both
models on identical images, scored on shared classes — **the deployed 104-class
model stays** and 0.4304 is reported with its long-tail caveat. A retrain that
does not win is not deployed.

### 10.5 Outcome, 2026-12-05: the fallback applied

Notebook 4 ran clean. 114 epochs, early-stopped at 84, **2338 boxes in and 2338
out** — the poisoning is gone by construction, which was the point. 32 classes
(31 menu + sink), grouped split, 1103 train / 206 val, 41.6 min, CPU latency
p50 177 ms.

The head-to-head reported the new model ahead on 24 shared menu classes,
0.3280 against 0.2998. **It did not survive weighting.** The figure is a
per-class mean, and eight of the 24 classes hold 16 of the 243 val boxes, so
6.6% of the data takes a third of the weight. Box-weighted, the new model loses
on every slice: −0.0193 overall, −0.0247 on PRIMARY classes, −0.0184 on the
PRIMARY+COUNTED classes that drive refunds. `rasgulla` has one val box and
moves 0.2487 → 0.9950; that single box is +0.031 of a per-class mean, more than
the entire +0.028 margin.

A tie inside noise is not a win, so the deployed weights stayed. Full working
in `MODEL_SELECTION.md` §4.

**The run still changed the paper.** It showed the 0.4304 was measured on a
split that was not grouped by source photo — v7 holds 1,309 images from 1,243
photos, so variants of one plate sat on both sides. Re-scoring the *deployed*
weights on a grouped split gives 0.2998, confirming both are ~30% models and
one was flattered by its split. That is the same defect as the spillage
augmentation leak, found independently, and it is now audit issue **D4**.

One correction to this notebook's own output: it prints "near zero here means
the poisoning is gone" at a correlation of **−0.610**, which is not near zero.
The missing-annotation poisoning *is* gone (−0.957 → −0.610 came from the sink
fix); the residual is ordinary class imbalance. Do not quote that sentence.
