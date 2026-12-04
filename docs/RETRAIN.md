# Retraining after the foreign-object + verifier update

Two independent jobs. Do them in either order, on either machine:

| part | what | needs a GPU? | time |
|---|---|---|---|
| [Part 1](#part-1--foreign-object-model) | train the new foreign-object YOLO model | **yes** (training PC) | ~1–2 h |
| [Part 2](#part-2--package-verifier-siamese) | refit the DINOv2 package verifier | no (GPU just faster) | ~5–15 min |

Commands use forward slashes, which work in PowerShell as well as macOS/Linux
shells. Run everything **from the repo root**, inside the activated venv.
Nothing depends on where the repo is cloned.

> **Until Part 2 is done, the app's Package Verification tab shows a "not
> ready" message.** The committed `hybrid_config.json` is from the old verifier
> and the new code refuses it on purpose rather than scoring with mismatched
> features. The other tabs are unaffected.

---

## Part 1 — Foreign-object model

### 1.1 Pull and install

```powershell
git pull
venv\Scripts\activate                 # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
```

No new packages were added, so pip should report everything as already
satisfied. If the venv doesn't exist yet on this machine, follow
[TRAINING.md](TRAINING.md) steps 0–3 first.

### 1.2 Put the Roboflow export in place

In Roboflow, export the dataset version **with augmentation**, in
**YOLOv11** format, as a zip. Extract it so that `data.yaml` lands at
`data/foreign_object/data.yaml`:

```
data/foreign_object/
├── data.yaml
├── train/images  train/labels
├── valid/images  valid/labels
└── test/images   test/labels
```

```powershell
Expand-Archive foreign_object.zip -DestinationPath data/foreign_object
# macOS/Linux: unzip foreign_object.zip -d data/foreign_object
```

Check that `data/foreign_object/data.yaml` lists exactly `safe_food`,
`insect` and `foreign_object` (any order). The folder is gitignored.

### 1.3 Split it without leaking augmented copies

```powershell
python backend/foreign_object_detect/dataset_tools/prepare_dataset.py --dry-run
python backend/foreign_object_detect/dataset_tools/prepare_dataset.py
```

<details><summary>Expected (shape; the counts depend on your export)</summary>

```
Found ~700 images from 266 source photos in ...\data\foreign_object
Classes (id order from the export): ['foreign_object', 'insect', 'safe_food']
  foreign_object,safe_food           NN photos -> .. train / .. valid / .. test
  insect,safe_food                   NN photos -> ...
  ...

Resulting split:
  train   ~213 photos   ~600 images  boxes={...}
  valid    ~27 photos     ~27 images  boxes={...}
  test     ~27 photos     ~27 images  boxes={...}

Wrote ...\data\foreign_object_prepared\data.yaml
```

**Check:** the photo counts add up to **266**, and valid/test have as many
images as photos (one per photo). If it says the class names don't match, fix
them in Roboflow and re-export. Don't edit the yaml by hand: the label files
use the ids in that order.

A `NOTE: N valid/test photo(s) only exist as train-split copies` line is
harmless: for those photos the image kept may be an augmented one.
</details>

### 1.4 Train

```powershell
python check_env.py                                   # foreign_object datasets should now be OK
python backend/foreign_object_detect/train.py
```

Same recipe as spillage: YOLOv11s, 768 px, 250 epochs, patience 50, batch 10.
The same flags work (`--batch -1`, `--workers 0` if dataloaders hang on
Windows, `--resume` after a crash).

<details><summary>Expected — startup</summary>

```
Validating dataset: ...\data\foreign_object_prepared\data.yaml
  classes: 3
  train    ~600 images    .... boxes
  val       ~27 images      .. boxes
  dataset OK

device:  cuda:0 NVIDIA ...
weights=yolo11s.pt  imgsz=768  batch=10  workers=4  amp=True
Overriding model.yaml nc=80 with nc=3
```

Check: `dataset OK`, `cuda:0`, `amp=True`, `nc=3`.
</details>

### 1.5 Evaluate, then deploy

```powershell
python backend/foreign_object_detect/evaluate.py --weights runs/foreign_object/yolov11s_foreign_v1/weights/best.pt
python backend/foreign_object_detect/train.py --deploy-only
```

`--deploy-only` should print `Classes: 3 (foreign_object, insect, safe_food)`.
**Open the confusion matrix** it points to: an `insect` or `foreign_object`
predicted as `safe_food` or `background` is the expensive mistake. With ~27
test images, read the matrix rather than the second decimal of mAP.

### 1.6 Smoke-test and commit

```powershell
python backend/foreign_object_detect/predict.py data/foreign_object_prepared/test/images/<any image>.jpg
cd frontend && npm run dev            # then /demo, "Foreign object" tab
```

Copy `results.png`, `results.csv`, `confusion_matrix.png` and `args.yaml` from
`runs/foreign_object/yolov11s_foreign_v1/` into
`docs/training_results/foreign_object_yolov11s_foreign_v1/`, then:

```powershell
git add backend/foreign_object_detect/best.pt docs/training_results
git commit -m "Add the trained foreign-object model"
git push
```

---

## Part 2 — Package verifier (siamese)

No network is trained. DINOv2 is used as-is; these steps compute similarities
and fit a 3-input logistic regression with a threshold. A GPU makes step 2.3
faster but a CPU is fine.

### 2.1 Pull and get the package photos

```powershell
git pull                               # skip if done in Part 1
```

The photos are not in git (889 MB). On a machine that doesn't have them, copy
`data/siamese/orders/` over from the Mac:

```bash
# on the Mac
cd <repo>
zip -r siamese_orders.zip data/siamese/orders
```

```powershell
Expand-Archive siamese_orders.zip -DestinationPath .     # macOS/Linux: unzip siamese_orders.zip
```

Expected layout: `data/siamese/orders/O001/O001_I001.jpg ... O001_I010.jpg`,
and so on up to O010. In each order, the first 5 photos by name are intact and
the last 5 damaged.

### 2.2 Metadata and pairs

```powershell
python backend/siamese/step1_metadata.py
python backend/siamese/step2_pairs.py
```

<details><summary>Expected (exact)</summary>

```
O001: 5 intact, 5 damaged (file order)
...
O010: 5 intact, 5 damaged (file order)

Images: 100   Orders: 10

Total pairs: 350  from 10 orders
intact_damaged    250
intact_intact     100
```

350, not the old 450: the damaged↔damaged pairs are gone on purpose (see
`backend/siamese/README.md`).
</details>

### 2.3 Features (DINOv2 ViT-B/14, 448 px)

```powershell
python backend/siamese/step3_features.py
```

The first run downloads the DINOv2 weights (~350 MB) from GitHub, so it needs
internet. Then it processes 100 images: seconds on a GPU, a few minutes on a
CPU. It writes `backend/siamese/data/dinov2_features.pt` (~100–150 MB,
gitignored, rebuilt by this command any time).

<details><summary>Expected</summary>

```
Using device: cuda          (or cpu)
Loading dinov2_vitb14_reg...
Extracting: 100%|████████| 100/100
Model dinov2_vitb14_reg at 448px on cuda
CLS (768,), patches (768, 768) (first image)
Saved 100 images to ...dinov2_features.pt  (1xx MB)
```

The patch count is `(448/14) × (336/14) = 768` for a 4:3 photo. It varies with
aspect ratio, and that's fine.

**If `dinov2_vitb14_reg` fails to load**, set `MODEL_NAME = "dinov2_vitb14"`
in `backend/siamese/package_verifier.py` and re-run from this step.
</details>

### 2.4 Scores

```powershell
python backend/siamese/step4_scores.py
```

Prints the mean similarity per pair type, then the **AUC** of each similarity
on its own (0.5 = chance, 1.0 = perfect) overall and per order.

**Baseline to beat:** on these same reference-style pairs, the old verifier's
features scored **0.681** (global) and **0.738** (patch).

### 2.5 Fit and validate

```powershell
python backend/siamese/step5_fit.py
```

Each order is scored by a model that never saw it (leave-one-order-out). It
prints the AUC, the share of changed packages caught (held at ≥80%), the share
of untouched packages passed, and a per-order table. Then it writes
`backend/siamese/data/hybrid_config.json`, which the app loads.

**Compare against the old verifier:** 82.8% of changes caught, but only **53%**
of untouched packages passed, measured on the same data it was fitted to. The
number to watch is "untouched packages passed" at ≥80% caught.

### 2.6 Check in the app and commit

```powershell
cd frontend && npm run dev            # then /demo, "Package chain" tab
```

The tab header now shows the model, the CV AUC and the share of changes caught.

```powershell
git add backend/siamese/data
git commit -m "Refit the package verifier on ViT-B/14 features"
git push
```

(`git add` skips the `.pt` cache automatically, since it's gitignored.)

### If the results disappoint

Everything below is a constant at the top of `backend/siamese/package_verifier.py`.
After changing one, re-run **2.3 → 2.5**:

| knob | default | try |
|---|---|---|
| `IMAGE_SIZE` | 448 | 518 or 616 for finer detail (slower) |
| `WORST_FRACTION` | 0.10 | 0.05 if damage is small, 0.2 if it's large |
| `MODEL_NAME` | `dinov2_vitb14_reg` | `dinov2_vitl14_reg`: stronger, ~3× slower |

The biggest lever is **more orders**. With 10 packages, one awkward order moves
every number. Add new orders as `data/siamese/orders/O011/intact/*.jpg` +
`O011/damaged/*.jpg` and re-run from 2.2. Shooting the reference and customer
photos from a similar angle on a plain background helps more than any setting
above.
