# Training runbook

Fresh `git clone` to trained weights, in order. **Commands are written for
Windows PowerShell**, since that is the training machine; macOS/Linux
equivalents follow each block where they differ.

Every path is relative to the repo root and no script contains a
machine-specific path — clone anywhere and it works.

Order: **set up → fetch all data → train spillage → train ingredients.**
All downloads together, then all GPU work together.

---

## What you need to transfer by hand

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
| `data/siamese/` | 889 MB | only for retraining the Siamese model — not needed for YOLO |

Do **not** copy `data/ingredients_detect/` from the Mac: 833 of its files are
corrupted iCloud placeholders there. Re-downloading fixes that permanently.

---

## 0. Windows prerequisites

- **Python 3.12** is the safest choice. Ultralytics 8.3.40 officially lists
  support up to 3.12, and every wheel this project needs exists for it.
  3.10–3.14 all have wheels, but 3.12 is the best-tested.
- **Enable long paths.** The Roboflow filenames are long, and Windows' 260-char
  limit can bite during dataset extraction. In an **admin** PowerShell:
  ```powershell
  Set-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" `
      -Name LongPathsEnabled -Value 1
  ```
  Then reboot. (Or install Git with "enable long paths" ticked.)
- **An NVIDIA driver recent enough for CUDA 12.6.** Check with `nvidia-smi`.

## 1. Clone and install — one command installs everything

```powershell
git clone https://github.com/jeett25/fraud-detection.git
cd fraud-detection

python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

macOS/Linux: `source venv/bin/activate` instead.

`requirements.txt` covers everything — torch, ultralytics, opencv, roboflow,
pyarrow, PyYAML, streamlit, scikit-learn and the rest. Versions are pinned to
the ones this pipeline was tested on.

## 2. Install the CUDA build of torch — required on Windows

**The PyPI torch wheels are CPU-only on Windows** (their CUDA dependencies are
marked Linux-only), so the install above gives you a CPU build. Replace it:

```powershell
pip uninstall -y torch torchvision
pip install torch==2.13.0 torchvision==0.28.0 --index-url https://download.pytorch.org/whl/cu126
```

`cu126` is the index that carries torch 2.13.0 for Windows — **cu121 has no
Windows wheels for this version**, so don't use it. For a different CUDA
version, check https://pytorch.org/get-started/locally/ and keep the same torch
version.

On Linux the default PyPI wheels already include CUDA; this step is only needed
if `check_env.py` reports no GPU.

## 3. Verify the environment — before downloading anything

```powershell
python check_env.py
```

Confirms the packages import, prints the **GPU name and VRAM**, and lists which
datasets are still missing. Exits non-zero on a blocking problem. If it reports
no GPU, fix that now — the training scripts refuse to start without one.

---

# Phase A — fetch and prepare all data

## 4. Spillage data

```powershell
Expand-Archive spillage_data.zip -DestinationPath .
python backend\spillage_detect\dataset_tools\prepare_dataset.py --dry-run
python backend\spillage_detect\dataset_tools\prepare_dataset.py
```

macOS/Linux: `unzip spillage_data.zip`.

Re-splits Roboflow's 627/36/17 into a stratified **544/68/68** — the original
17-image test set was too small to measure anything. Seeded, so the split is
identical on every machine.

## 5. Ingredient data from Roboflow

The notebook used project `fraud-bvvrn`, but the committed `data.yaml` records
`fraud-v2-gcy48`. **Check which matches the 53 classes before downloading:**

```powershell
$env:ROBOFLOW_API_KEY = "your_key_here"
python backend\ingredients_detect\dataset_tools\download_roboflow.py --list
python backend\ingredients_detect\dataset_tools\download_roboflow.py --project fraud-v2-gcy48
python backend\ingredients_detect\dataset_tools\analyze_dataset.py
```

cmd.exe: `set ROBOFLOW_API_KEY=your_key_here`
macOS/Linux: `export ROBOFLOW_API_KEY=your_key_here`

In the analyze output check: image and label counts match, `polygon lines: 0`,
no out-of-range class ids. Only if polygons or duplicates appear:

```powershell
python backend\ingredients_detect\dataset_tools\fix_labels.py --dry-run
python backend\ingredients_detect\dataset_tools\fix_labels.py
```

> The API key shared earlier should be treated as compromised — rotate it in
> Roboflow first. Never put it in a file; this repo is public.

## 6. FoodSeg103 and the merge

```powershell
python backend\ingredients_detect\dataset_tools\download_foodseg.py       # 1.2 GB
python backend\ingredients_detect\dataset_tools\foodseg_to_yolo.py        # ~30 min, CPU-bound
python backend\ingredients_detect\dataset_tools\build_merged_dataset.py   # must print "Audit: PASSED"
python backend\ingredients_detect\dataset_tools\analyze_dataset.py --dataset data\ingredients_merged
```

The downloader skips files already complete, so re-run it if the connection
drops.

Expected: **104 classes** — your original 53 at ids 0–52 (untouched) plus 51
imported FoodSeg classes at ids 53–103.

The conversion is image decoding, so it uses CPU rather than GPU. That is
expected and cannot be meaningfully accelerated by the card.

## 7. Re-check before the long runs

```powershell
python check_env.py
```

Everything under Datasets should now read OK.

---

# Phase B — training

## 8. Spillage model (short — do this first)

```powershell
python backend\spillage_detect\train.py
python backend\spillage_detect\evaluate.py
python backend\spillage_detect\train.py --deploy
```

544 training images over 2 classes, so this finishes quickly and early stopping
usually ends it well before 250 epochs. A 2-epoch smoke run already reached
0.995 mAP50 on `spill`.

In the `evaluate.py` output, check the **confusion matrix**: a real spill
predicted as `neat` is the expensive error for complaint handling.

## 9. Ingredient model (the long one)

```powershell
python backend\ingredients_detect\train.py
python backend\ingredients_detect\evaluate.py
python backend\ingredients_detect\train.py --deploy
```

Defaults are the v2 Colab recipe: YOLOv11s, 768 px, 250 epochs, patience 50,
batch 10. Tune for the card:

```powershell
python backend\ingredients_detect\train.py --batch 16 --workers 8   # bigger GPU
python backend\ingredients_detect\train.py --batch -1               # auto-size to VRAM
```

If dataloader workers cause trouble on Windows (it uses spawn rather than fork),
drop to `--workers 0` — slower, but reliable.

Both trainers:
- **refuse to start without a GPU** (override with `--allow-cpu`)
- print the GPU name, VRAM and whether AMP is on, before the first epoch
- validate the dataset first, so bad labels fail in seconds not hours
- checkpoint every 20 epochs — after a crash, `--resume` continues

Weights land in `runs\<model>\<name>\weights\best.pt`, and `--deploy` copies that
over the file the app loads.

## 10. Run the app

```powershell
streamlit run frontend\app.py
```

---

## Known gotchas

- **`data.yaml` must not contain a `path:` key.** Ultralytics resolves a relative
  `path` against its global `settings['datasets_dir']`, *not* the yaml file, so
  `path: .` silently points elsewhere and training dies instantly. Generated
  yamls omit it deliberately — don't add it back.
- **If Ultralytics hunts for the dataset in a strange folder**, its stored
  `datasets_dir` is stale: check `yolo settings` and reset.
- **`cu121` has no Windows wheels** for torch 2.13.0. Use `cu126`.
- **Long-path errors during extraction** mean step 0's `LongPathsEnabled` was
  skipped.
- **Both `opencv-python` and `opencv-python-headless` are installed.** That is
  expected: ultralytics requires the first, roboflow the second, and they are
  separate packages providing the same `cv2`. They are pinned to the same
  version so it does not matter which wins.
- **`ImportError: libGL.so.1`** — Linux only, not Windows. Fix with
  `sudo apt install -y libgl1 libglib2.0-0`.
- **The class set changed from 53 to 104**, so the old `best.pt` detection head
  can't be reused. `train.py` starts from COCO-pretrained `yolo11s.pt`.
- **`copy_paste=0.1`** in the ingredient recipe is a no-op — Ultralytics applies
  it only to segmentation labels. Kept to match the original run.
- **FoodSeg boxes come from semantic masks**, so touching items of one class
  merge into a single box (a pile of fries → one box). Discrete items (berries,
  eggs) separate correctly. The original 53 classes are unaffected.
- **Spillage augmentation is on-the-fly only.** Mosaic, HSV, flips, scaling and
  erasing are applied fresh each epoch. Don't pre-generate augmented copies: it
  wastes disk, and if done before splitting it leaks near-identical frames into
  valid/test and inflates the scores.
