# Training runbook

Everything needed to go from a fresh `git clone` to trained weights, in order.
Written for the training PC. Every path below is relative to the repo root, and
no script contains a machine-specific path — clone anywhere and it works.

---

## 0. What is NOT in this repo

Git holds the code, the dataset configs, the trained `best.pt` and the Siamese
results. Training **images** are excluded (too large), so they must be brought in
separately. Three of the four are re-downloadable with a command; only one
genuinely needs transferring.

| what | size | how to get it |
|---|---|---|
| `data/ingredients_detect/` — Roboflow ingredient dataset | ~70 MB | **re-download** (step 2). Do NOT copy from the laptop — 833 of its files are corrupted iCloud placeholders there. |
| `data/foodseg103_raw/` — FoodSeg103 parquet | 1.2 GB | **re-download** (step 4) |
| `data/spillage/` — Roboflow spill dataset | 36 MB | **zip and transfer**, or re-download from Roboflow (`spill-mcspt` v3) |
| `data/siamese/` — package photos | 889 MB | only needed to retrain the Siamese model. Not needed for YOLO training. |

So the **minimum to transfer is `data/spillage/` (36 MB)**. Everything else can
be fetched on the training PC.

```bash
# on the laptop
cd ~/Desktop/projects/fraud-detection
zip -r spillage_data.zip data/spillage
# on the training PC, from the repo root
unzip spillage_data.zip
```

Optional: `data/ingredients_merged/` (~630 MB) is the converted FoodSeg output.
Transferring it skips steps 4–5 (a ~1.2 GB download plus ~30 min of conversion).
Regenerating it on the training PC is usually simpler.

---

## 1. Set up

```bash
git clone https://github.com/jeett25/fraud-detection.git
cd fraud-detection

python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
pip install roboflow              # only needed for step 2
```

Install the CUDA build of PyTorch for your GPU first if the default wheel comes
out CPU-only: https://pytorch.org/get-started/locally/

Check the GPU is visible:
```bash
python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

---

## 2. Download the ingredient dataset

The notebook used Roboflow project `fraud-bvvrn`, but the committed `data.yaml`
records `fraud-v2-gcy48`. **Check which one matches the 53 classes first:**

```bash
export ROBOFLOW_API_KEY=your_key_here      # Windows: set ROBOFLOW_API_KEY=...
python backend/ingredients_detect/dataset_tools/download_roboflow.py --list
```

Then download whichever is correct:
```bash
python backend/ingredients_detect/dataset_tools/download_roboflow.py --project fraud-v2-gcy48
```

> The old key was shared in chat and should be treated as compromised — rotate it
> in Roboflow before use. Never put it in a file; this repo is public.

---

## 3. Check what arrived

```bash
python backend/ingredients_detect/dataset_tools/analyze_dataset.py
```

Look for: images vs labels counts matching, `polygon lines: 0`, no out-of-range
class ids. Only if polygons or duplicates show up:

```bash
python backend/ingredients_detect/dataset_tools/fix_labels.py --dry-run
python backend/ingredients_detect/dataset_tools/fix_labels.py
```

---

## 4. Download FoodSeg103 (1.2 GB)

```bash
mkdir -p data/foodseg103_raw && cd data/foodseg103_raw
B=https://huggingface.co/datasets/AliJkr/FoodSeg103/resolve/main
for f in train-00000-of-00003 train-00001-of-00003 train-00002-of-00003 validation-00000-of-00001; do
  curl -L "$B/data/$f.parquet" -o "$f.parquet"
done
cd ../..
```

---

## 5. Build the merged dataset

```bash
python backend/ingredients_detect/dataset_tools/foodseg_to_yolo.py      # ~30 min
python backend/ingredients_detect/dataset_tools/build_merged_dataset.py
python backend/ingredients_detect/dataset_tools/analyze_dataset.py --dataset data/ingredients_merged
```

Expected: **104 classes** — your original 53 (ids 0–52, untouched) plus 51
imported FoodSeg classes (ids 53–103). The audit must print `PASSED`.

---

## 6. Train the ingredient model

```bash
python backend/ingredients_detect/train.py
```

Validates the dataset first and refuses to start on bad labels, so failures
happen in seconds rather than hours in. Defaults match the v2 Colab recipe:
YOLOv11s, 768 px, 250 epochs, patience 50, batch 10.

Tuning for the machine:
```bash
python backend/ingredients_detect/train.py --batch 16    # more VRAM
python backend/ingredients_detect/train.py --batch -1    # let Ultralytics choose
python backend/ingredients_detect/train.py --workers 8
```

If it dies partway, checkpoints are written every 20 epochs:
```bash
python backend/ingredients_detect/train.py --resume
```

Output: `runs/ingredients/yolov11s_food_v2/weights/best.pt`

---

## 7. Evaluate and deploy

```bash
python backend/ingredients_detect/evaluate.py
```

Reports test-set mAP plus per-class scores, worst first. Classes absent from the
split are listed separately rather than given a fake score.

```bash
cp runs/ingredients/yolov11s_food_v2/weights/best.pt backend/ingredients_detect/best.pt
# or: python backend/ingredients_detect/train.py --deploy
```

---

## 8. Spillage model (optional, after its data is final)

Hold off until the spillage dataset is complete — more data is planned.

```bash
python backend/spillage_detect/dataset_tools/prepare_dataset.py --dry-run
python backend/spillage_detect/dataset_tools/prepare_dataset.py
python backend/spillage_detect/train.py
python backend/spillage_detect/evaluate.py
```

The re-split turns Roboflow's 627/36/17 into a stratified 544/68/68, because a
17-image test set can't measure anything. A 2-epoch smoke run already reached
0.995 mAP50 on `spill`, so this model trains quickly.

---

## 9. Run the app

```bash
streamlit run frontend/app.py
```

---

## Known gotchas

- **`data.yaml` must not contain a `path:` key.** Ultralytics resolves a relative
  `path` against its global `settings['datasets_dir']`, *not* against the yaml
  file, so `path: .` silently points somewhere else and training dies instantly.
  Generated yamls omit it on purpose; don't add it back.
- **If Ultralytics looks in a strange folder for the dataset**, its stored
  `datasets_dir` is stale. Check `yolo settings` and reset if needed.
- **The class set changed from 53 to 104**, so the existing `best.pt` detection
  head can't be reused. `train.py` starts from COCO-pretrained `yolo11s.pt`.
- **`copy_paste=0.1`** in the ingredient recipe is a no-op — Ultralytics only
  applies it to segmentation labels. Kept to match the original run.
- **FoodSeg boxes come from semantic masks**, so touching items of one class
  merge into a single box (a pile of fries → one box). Discrete items (berries,
  eggs) separate correctly. The original 53 classes are unaffected.
