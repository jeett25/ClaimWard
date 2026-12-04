# Training runbook

Everything needed to go from a fresh `git clone` to trained weights, in order,
with the output you should expect at each step.

**Commands are written for Windows PowerShell** (the training machine);
macOS/Linux equivalents are noted where they differ. Every path is relative to
the repo root — clone anywhere and it works.

**Order:** set up → fetch all data → train spillage → train ingredients.
All downloads together, then all GPU work together.

> **Already set up and only retraining the foreign-object model or the package
> verifier?** Follow [RETRAIN.md](RETRAIN.md) instead.

> **How to read this:** each step shows the command, then what success looks
> like. If your output differs in a way that isn't flagged as "varies", stop and
> check before moving on — especially before the long training runs.

---

## Contents

| phase | steps |
|---|---|
| Transfer | [What to copy from the Mac](#what-to-copy-from-the-mac) |
| Setup | [0 prerequisites](#step-0--windows-prerequisites) · [1 install](#step-1--clone-and-install) · [2 CUDA torch](#step-2--install-the-cuda-build-of-torch-windows-only) · [3 verify](#step-3--verify-the-environment) |
| Data | [4 spillage](#step-4--spillage-data) · [5 ingredients](#step-5--ingredient-data-from-roboflow) · [6 FoodSeg + merge](#step-6--foodseg103-and-the-merge) · [7 re-check](#step-7--re-check-before-training) |
| Training | [8 spillage](#step-8--train-the-spillage-model) · [9 ingredients](#step-9--train-the-ingredient-model) |
| Done | [10 run the app](#step-10--run-the-app) |

---

## What to copy from the Mac

**Only `data/spillage/` (36 MB).** Everything else is in git or downloaded by a
command below.

```bash
# on the Mac
cd ~/Desktop/projects/fraud-detection
zip -r spillage_data.zip data/spillage
```

| not in git | size | how it is obtained |
|---|---|---|
| `data/spillage/` | 36 MB | **the zip above** (or re-download `spill-mcspt` v3 from Roboflow) |
| `data/ingredients_detect/` | ~70 MB | re-downloaded in step 5 |
| `data/foodseg103_raw/` | 1.2 GB | downloaded in step 6 |
| `data/siamese/` | 889 MB | only for retraining the Siamese model — **not needed for YOLO** |

Do **not** copy `data/ingredients_detect/` from the Mac: 833 of its files are
corrupted iCloud placeholders there. Re-downloading fixes that permanently.

---

## Step 0 — Windows prerequisites

**Python 3.12** is the safest choice: Ultralytics 8.3.40 officially lists
support up to 3.12, and every wheel this project needs exists for it. 3.10–3.14
all have wheels, but 3.12 is the best-tested.

**Enable long paths.** Roboflow filenames run ~100 characters and Windows caps
paths at 260, which bites during dataset extraction. In an **administrator**
PowerShell:

```powershell
Set-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" `
    -Name LongPathsEnabled -Value 1
```

Reboot afterwards.

**Check the GPU driver:**

```powershell
nvidia-smi
```

<details><summary>Expected</summary>

A table showing the GPU name, driver version and memory. The **CUDA Version**
in the top-right must be **12.6 or newer** for step 2.

If `nvidia-smi` is not recognised, the NVIDIA driver is not installed — install
it before continuing.
</details>

---

## Step 1 — Clone and install

```powershell
git clone https://github.com/jeett25/fraud-detection.git
cd fraud-detection

python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

macOS/Linux: `source venv/bin/activate`

**This is the only install command.** `requirements.txt` covers torch,
ultralytics, opencv, roboflow, pyarrow, PyYAML, streamlit, scikit-learn and the
rest, pinned to tested versions.

<details><summary>Expected</summary>

```
Successfully installed GitPython-3.2.0 Jinja2-3.1.6 ... torch-2.13.0
torchvision-0.28.0 ultralytics-8.3.40 opencv-python-4.11.0.86
opencv-python-headless-4.11.0.86 roboflow-1.7.0 ...
```

Roughly 70 packages. **No `ERROR:` lines and no dependency conflicts.**

Seeing *both* `opencv-python` and `opencv-python-headless` is correct — they
are separate packages providing the same `cv2`, required by ultralytics and
roboflow respectively, and pinned to the same version so it doesn't matter
which wins.
</details>

---

## Step 2 — Install the CUDA build of torch (Windows only)

**The PyPI torch wheels are CPU-only on Windows** — their CUDA dependencies are
declared Linux-only, so step 1 always gives you a CPU build. Replace it:

```powershell
pip uninstall -y torch torchvision
pip install torch==2.13.0 torchvision==0.28.0 --index-url https://download.pytorch.org/whl/cu126
```

`cu126` is the index carrying torch 2.13.0 for Windows. **`cu121` has no Windows
wheels for this version** — don't use it. For a different CUDA version see
https://pytorch.org/get-started/locally/ but keep torch at 2.13.0.

On Linux the default wheels already include CUDA; skip this unless step 3
reports no GPU.

<details><summary>Expected</summary>

```
Successfully installed torch-2.13.0+cu126 torchvision-0.28.0+cu126
```

The **`+cu126`** suffix is the thing to check. Without it you still have the CPU
build and training will refuse to start in step 8.
</details>

---

## Step 3 — Verify the environment

```powershell
python check_env.py
```

Run this **before** downloading 1.2 GB of data.

<details><summary>Expected</summary>

```
============================================================
ENVIRONMENT CHECK
============================================================
repo:   C:\...\fraud-detection
python: 3.12.x  (C:\...\fraud-detection\venv\Scripts\python.exe)
system: Windows 11 (AMD64)

--- Packages
[  OK  ] torch  2.13.0+cu126
[  OK  ] torchvision  0.28.0+cu126
[  OK  ] ultralytics  8.3.40
[  OK  ] cv2  4.11.0
[  OK  ] numpy  1.26.4
[  OK  ] pandas  2.2.3
[  OK  ] PIL  11.0.0
[  OK  ] yaml  6.0.3
[  OK  ] pyarrow  25.0.1
[  OK  ] streamlit  1.40.0
[  OK  ] roboflow  (dataset download)

--- Compute
[  OK  ] torch  2.13.0+cu126
[  OK  ] CUDA available  built against CUDA 12.6
[  OK  ]   gpu 0  NVIDIA GeForce RTX ...  24.0 GB

--- Datasets
[ WARN ] raw spillage export  missing (data/spillage)
[ WARN ] prepared spillage split  missing (data/spillage_prepared)
...
--- Weights
[  OK  ] ingredient model  backend/ingredients_detect/best.pt  (18.4 MB)
[ WARN ] spillage model  not trained yet

No blocking issues. Safe to proceed with TRAINING.md.
```

**The line that matters is `CUDA available`.** If it says `[ FAIL ] No GPU`,
go back to step 2 — training will refuse to start otherwise.

Dataset WARNs are expected at this point; they clear as you work through
phase A. Exit code is 0 when there are no blocking issues.
</details>

---

# Phase A — fetch and prepare all data

## Step 4 — Spillage data

```powershell
Expand-Archive spillage_data.zip -DestinationPath .
python backend\spillage_detect\dataset_tools\prepare_dataset.py --dry-run
python backend\spillage_detect\dataset_tools\prepare_dataset.py
```

macOS/Linux: `unzip spillage_data.zip`

Roboflow ships 627/36/17, so its test set is 17 images — too small to measure
anything. This re-splits to a stratified **544/68/68**, seeded so every machine
produces the identical split.

<details><summary>Expected (exact — this is deterministic)</summary>

```
Found 680 images in ...\data\spillage
  stratum 0         322 images -> 258 train / 32 valid / 32 test
  stratum 1         358 images -> 286 train / 36 valid / 36 test

Resulting split:
  train   544 images  boxes={'neat': 376, 'spill': 289}
  valid    68 images  boxes={'neat': 45, 'spill': 36}
  test     68 images  boxes={'neat': 40, 'spill': 36}

Wrote ...\data\spillage_prepared\data.yaml
```

The `--dry-run` prints the same split and writes nothing. **These numbers should
match exactly** — if they don't, the zip didn't extract completely.
</details>

---

## Step 5 — Ingredient data from Roboflow

The live project is **`fraud-v2-gcy48`** (confirmed from the dashboard: the
model URL reads `fraud-v2-gcy48/6`). The `fraud-bvvrn` in the old notebook is
stale — ignore it.

Use **version 6**, the newest: **1,896 images**, against 1,121 in v4. That is
~70% more training data, and it is the default the script uses.

```powershell
$env:ROBOFLOW_API_KEY = "your_key_here"
python backend\ingredients_detect\dataset_tools\download_roboflow.py --list
```

cmd.exe: `set ROBOFLOW_API_KEY=your_key_here`
macOS/Linux: `export ROBOFLOW_API_KEY=your_key_here`

> Rotate the key first — the old one was shared in chat. Never put it in a file;
> this repo is public.

<details><summary>Expected</summary>

One block per project, each listing available versions and class names. Pick the
one whose classes match the 53 in `data/ingredients_detect/data.yaml`
(Medu Vada, Sambhar, apple, … vada sambhar).

If a project errors with an auth message, the key is wrong or lacks access to
that workspace.
</details>

Then download and check it:

```powershell
python backend\ingredients_detect\dataset_tools\download_roboflow.py --project fraud-v2-gcy48 --version 6
python backend\ingredients_detect\dataset_tools\analyze_dataset.py
```

<details><summary>Expected</summary>

```
Dataset ready: ...\data\ingredients_detect
  train    1xxx images,  1xxx labels
  valid     1xx images,   1xx labels
  test      1xx images,   1xx labels
  total    1896 images

This version declares 53 classes.
Class list matches class_mapping.json - no rebuild needed.
```

**The last line is the one that matters.** v6 has more images than v4, and a
newer version may also have added or renamed a class. If it instead prints
`*** CLASS LIST DIFFERS`, do what it says before going any further:

```powershell
python backend\ingredients_detect\dataset_tools\rebuild_class_mapping.py
```

Our Roboflow classes occupy ids 0..n-1 and the FoodSeg imports are appended
after them, so a changed base class list shifts every imported id. Rebuilding
regenerates the mapping from the class list actually downloaded.

Then from `analyze_dataset.py`:

```
Dataset: data\ingredients_detect
Classes declared: 53

--- Split sizes
  train    1671 images    1671 labels     3057 boxes
  valid     115 images     115 labels      172 boxes
  test      110 images     110 labels      242 boxes

--- Annotation format
  box lines:       3471
  polygon lines:   26855
  malformed lines: 0
  empty label files: 18
  files mixing box+polygon: 805
  -> run fix_labels.py to convert polygons to boxes before training
```

**v6 is mostly polygon-annotated**, unlike v4 which was pure boxes — so a large
`polygon lines` count here is expected, not a problem. **What must be true:**
- images and labels match in every split (1671 / 115 / 110, total 1896)
- `malformed lines: 0`
- no "class id outside 0..52" warnings

The ~18 empty label files are images with no annotations; YOLO treats them as
background negatives, which is harmless. Note any class listed under `<30
instances` — it will score near 0 in evaluation.
</details>

**v6 needs this step** — the polygons above must become boxes before training:

```powershell
python backend\ingredients_detect\dataset_tools\fix_labels.py --dry-run
python backend\ingredients_detect\dataset_tools\fix_labels.py
```

<details><summary>Expected</summary>

```
files scanned:        1896
files changed:        1617
box annotations:      3471
polygons converted:   26855
duplicates removed:   30
zero-size dropped:    0
unparseable dropped:  0
```

**`unparseable dropped: 0` is the line that matters** — anything above zero
means annotations were silently discarded and the export is suspect.

Each split's `labels` folder is backed up to `labels.bak` first, so this is
reversible.

Then confirm the conversion took:

```powershell
python backend\ingredients_detect\dataset_tools\analyze_dataset.py
```

`polygon lines:` must now read **0**, and `files mixing box+polygon: 0`.
</details>

---

## Step 6 — FoodSeg103 and the merge

```powershell
python backend\ingredients_detect\dataset_tools\download_foodseg.py
```

<details><summary>Expected (~1.2 GB)</summary>

```
Downloading FoodSeg103 into ...\data\foodseg103_raw

  train-00000-of-00003.parquet: downloading 335.0 MB
    335.0 MB / 335.0 MB  (100.0%)
  train-00001-of-00003.parquet: downloading 340.3 MB
    340.3 MB / 340.3 MB  (100.0%)
  train-00002-of-00003.parquet: downloading 411.5 MB
    411.5 MB / 411.5 MB  (100.0%)
  validation-00000-of-00001.parquet: downloading 109.9 MB
    109.9 MB / 109.9 MB  (100.0%)
  id2label.json: downloading 1.8 KB

All files present (1.2 GB of parquet data).
```

If the connection drops, **just re-run it** — completed files are skipped with
`already present ... - skipping`.
</details>

```powershell
python backend\ingredients_detect\dataset_tools\foodseg_to_yolo.py
```

Converts semantic masks to YOLO boxes. **Takes ~30 minutes and uses CPU, not
GPU** — it is image decoding, which the card can't meaningfully accelerate.

<details><summary>Expected (exact — deterministic)</summary>

```
Importing 51 FoodSeg103 classes -> merged ids 53..103

[train] reading 3 parquet file(s)
  [train] 250 images converted
  ...
[valid] reading 1 parquet file(s)
  ...

====================================================
FOODSEG103 -> YOLO CONVERSION COMPLETE
====================================================
  train    4848 images
  valid    1052 images
  test     1009 images
  boxes written: 20880
  images skipped (no imported class): 209

Boxes per imported class:
   53 candy                          96
   54 french fries                  271
   ...
  103 cilantro mint                1444
```

**These numbers should match exactly.** Largest classes: bread 2279,
chicken duck 1584, sauce 1454, cilantro mint 1444, steak 1381. Smallest: soy 54.

FoodSeg has no test split, so half its validation set is routed to test
(hashed by filename, so it's stable) — otherwise the new classes would never be
tested.
</details>

```powershell
python backend\ingredients_detect\dataset_tools\build_merged_dataset.py
python backend\ingredients_detect\dataset_tools\analyze_dataset.py --dataset data\ingredients_merged
```

<details><summary>Expected</summary>

```
Copying base dataset from ...\data\ingredients_detect
  train  copied  1671 images,  1671 labels
  valid  copied   115 images,   115 labels
  test   copied   110 images,   110 labels

Wrote ...\data\ingredients_merged\data.yaml  (104 classes)

Auditing merged dataset...
  train    6519 images (base 1671, foodseg 4848)   ~18000 boxes  empty=18  no_label=0
  valid    1167 images (base  115, foodseg 1052)    ~3200 boxes  empty=0   no_label=0
  test     1119 images (base  110, foodseg 1009)    ~3300 boxes  empty=0   no_label=0

Audit: PASSED
```

**The must-haves:**
- `Audit: PASSED`
- **104 classes**
- the `foodseg` counts are exactly 4848 / 1052 / 1009
- `empty=0` and `no_label=0`

Totals come to roughly 8,800 images. The `base` counts follow whichever
Roboflow version you downloaded (1671/115/110 for v6).

`analyze_dataset.py` on the merged set should then show `polygon lines: 0`,
`malformed lines: 0`, and far fewer zero-instance classes than before.
</details>

---

## Step 7 — Re-check before training

```powershell
python check_env.py
```

<details><summary>Expected</summary>

Everything under `--- Datasets` now reads `[  OK  ]`, with image counts beside
each. `No blocking issues.` at the end.
</details>

---

# Phase B — training

## Step 8 — Train the spillage model

Short run — do this one first, since its data is final.

```powershell
python backend\spillage_detect\train.py
```

<details><summary>Expected — startup</summary>

```
Validating dataset: ...\data\spillage_prepared\data.yaml
  classes: 2
  train    544 images      665 boxes
  val       68 images       81 boxes
  dataset OK

device:  cuda:0 NVIDIA GeForce RTX ... (24.0 GB)
weights=yolo11s.pt  imgsz=768  batch=10  workers=4  amp=True
Ultralytics 8.3.40 ... CUDA:0 (NVIDIA GeForce RTX ...)
Overriding model.yaml nc=80 with nc=2
```

**Check three things before walking away:**
1. `dataset OK` — labels validated
2. `device: cuda:0 <your GPU>` — not CPU, not MPS
3. `amp=True` — mixed precision active (CUDA only)

Then per-epoch rows of `box_loss / cls_loss / dfl_loss` and a validation line.
Early stopping usually ends it well before 250 epochs.
</details>

<details><summary>Expected — finish</summary>

```
====================================================
TRAINING COMPLETE
====================================================
Best weights: ...\runs\spillage\yolov11s_spill_v1\weights\best.pt
Plots:        ...\runs\spillage\yolov11s_spill_v1
```

A 2-epoch smoke run already reached **0.995 mAP50 on `spill`**, so expect high
numbers quickly. If it plateaus far below that, something is wrong with the
data rather than the recipe.
</details>

```powershell
python backend\spillage_detect\evaluate.py
python backend\spillage_detect\train.py --deploy
```

<details><summary>Expected</summary>

```
====================================================
RESULTS (test split)
====================================================
mAP@50:     0.9xx
mAP@50-95:  0.7xx
Precision:  0.9xx
Recall:     0.9xx

Per-class:
  neat         mAP@50-95 0.7xx
  spill        mAP@50-95 0.8xx

Confusion matrix saved under: ...\runs\detect\val
```

**Open the confusion matrix.** For complaint handling the expensive error is a
real spill predicted as `neat` — check that cell specifically, not just the
headline mAP.

`--deploy` then prints `Deployed -> ...\backend\spillage_detect\best.pt`.
</details>

---

## Step 9 — Train the ingredient model

The long one. Defaults are the v2 Colab recipe: YOLOv11s, 768 px, 250 epochs,
patience 50, batch 10.

```powershell
python backend\ingredients_detect\train.py
```

Tune for the card:

```powershell
python backend\ingredients_detect\train.py --batch 16 --workers 8   # bigger GPU
python backend\ingredients_detect\train.py --batch -1               # auto-size to VRAM
python backend\ingredients_detect\train.py --workers 0              # if dataloaders hang on Windows
```

<details><summary>Expected — startup</summary>

```
Validating dataset: ...\data\ingredients_merged\data.yaml
  classes: 104
  train   6519 images    ~18000 boxes
  val     1167 images     ~3200 boxes
  dataset OK

device:  cuda:0 NVIDIA GeForce RTX ... (24.0 GB)
weights=yolo11s.pt  imgsz=768  batch=10  workers=4  amp=True
Overriding model.yaml nc=80 with nc=104
```

`nc=104` confirms the merged class set. If it says 53, you pointed at the wrong
`data.yaml`.

**If it exits immediately with "No GPU detected"**, step 2 didn't take — check
for `+cu126` in `pip show torch`.
</details>

**If it crashes partway**, checkpoints are written every 20 epochs:

```powershell
python backend\ingredients_detect\train.py --resume
```

```powershell
python backend\ingredients_detect\evaluate.py
python backend\ingredients_detect\train.py --deploy
```

<details><summary>Expected</summary>

```
RESULTS (test split)
====================================================
mAP@50:     0.xxx
mAP@50-95:  0.xxx
Precision:  0.xxx
Recall:     0.xxx

Per-class mAP@50-95 (104 classes evaluated, worst first):
  <class>                      0.0xxx   <-- weak
  ...

N class(es) below 0.20 mAP - usually too few training instances.
```

Classes absent from the test split are listed separately as "not evaluated"
rather than given a fake score.

Compare the per-class numbers for your **original 53 classes** against the
current model — those should not have regressed. The imported FoodSeg classes
will generally score lower, since their boxes come from segmentation masks.
</details>

---

## Step 10 — Run the app

```powershell
cd frontend; npm run dev
```

<details><summary>Expected</summary>

Opens at http://localhost:3000/demo with four tabs: **Ingredients**,
**Spillage**, **Foreign object** and **Package chain**. Upload an image in the
first; it should report detections using your newly trained weights. The
backend has to be running too, since the page calls `/api/demo/*`.
The foreign-object model and the package verifier are trained separately, see
[RETRAIN.md](RETRAIN.md).
</details>

---

## Known gotchas

- **`data.yaml` must not contain a `path:` key.** Ultralytics resolves a relative
  `path` against its global `settings['datasets_dir']`, *not* the yaml file, so
  `path: .` silently points elsewhere and training dies instantly. Generated
  yamls omit it deliberately — don't add it back.
- **If Ultralytics hunts for the dataset in a strange folder**, its stored
  `datasets_dir` is stale: run `yolo settings` and reset it.
- **`cu121` has no Windows wheels** for torch 2.13.0. Use `cu126`.
- **Long-path errors during extraction** mean step 0's `LongPathsEnabled` was
  skipped or the machine wasn't rebooted.
- **Dataloader hangs on Windows** — it uses spawn rather than fork. Use
  `--workers 0`.
- **Both OpenCV packages installed** is expected (ultralytics needs
  `opencv-python`, roboflow needs `opencv-python-headless`); same version, so
  either is fine.
- **`ImportError: libGL.so.1`** is Linux-only, not Windows:
  `sudo apt install -y libgl1 libglib2.0-0`.
- **The class set changed from 53 to 104**, so the old `best.pt` head can't be
  reused. `train.py` starts from COCO-pretrained `yolo11s.pt`.
- **Training a model does not put it in the app.** The weights land in
  `runs\...\weights\best.pt` and must be copied to
  `backend\<model>\best.pt` with `--deploy-only`. Until then the app keeps
  loading the previous model, which looks like a broken model rather than a
  stale one. `python check_env.py` prints each deployed model's class count --
  the ingredient model should say **104 classes**, not 53.
- **`copy_paste=0.1`** is a no-op — Ultralytics applies it only to segmentation
  labels. Kept to match the original run.
- **FoodSeg boxes come from semantic masks**, so touching items of one class
  merge into a single box (a pile of fries → one box). Discrete items (berries,
  eggs) separate correctly. The original 53 classes are unaffected.
- **Spillage augmentation is on-the-fly only.** Mosaic, HSV, flips, scaling and
  erasing are applied fresh each epoch. Don't pre-generate augmented copies: it
  wastes disk, and if done before splitting it leaks near-identical frames into
  valid/test and inflates the scores.
