# Spillage detection (neat vs spill)

YOLOv11 detector that answers one question for the complaint workflow: **is this
delivery spilled?** Two classes, `neat` and `spill`, from the Roboflow
`spill-mcspt` v3 dataset in `data/spillage/`.

Built to mirror `backend/ingredients_detect/` — same training recipe, same
portable-path rules, same preflight validation — so results between the two
models stay comparable.

## Files

| file | purpose |
|---|---|
| `config.py` | paths, derived from the repo layout |
| `spill_core.py` | inference logic for the app (no UI imports) |
| `train.py` | training, same hyperparameters as the ingredient model |
| `evaluate.py` | test-split metrics + confusion matrix |
| `predict.py` | single-image verdict from the command line |
| `dataset_tools/prepare_dataset.py` | stratified 80/10/10 re-split + correct `data.yaml` |

## Usage

```bash
# 1. re-split the raw export (see "Why re-split" below)
python backend/spillage_detect/dataset_tools/prepare_dataset.py --dry-run
python backend/spillage_detect/dataset_tools/prepare_dataset.py

# 2. train
python backend/spillage_detect/train.py

# 3. evaluate, then deploy the weights the app loads
python backend/spillage_detect/evaluate.py
python backend/spillage_detect/train.py --deploy      # or copy best.pt yourself

# single image
python backend/spillage_detect/predict.py some_photo.jpg
```

## Why re-split

The Roboflow export is **627 train / 36 valid / 17 test**. A 17-image test set
is not enough to measure anything: one bad prediction swings mAP by about 6%.
`prepare_dataset.py` pools all 680 images and re-splits **80/10/10**
(~544/68/68), stratified on which classes appear in each image so every split
keeps a representative mix of neat-only, spill-only and both.

The split is seeded (`--seed 42`), so every machine produces the identical split
— results stay reproducible. Output goes to `data/spillage_prepared/`, leaving
the original `data/spillage/` untouched.

It also fixes a bug in the exported yaml: Roboflow writes `train: ../train/images`,
which resolves one level *above* the dataset and points at nothing.

## About "more data"

Ultralytics already augments on the fly — mosaic, HSV jitter, rotation,
translation, scaling, horizontal flip and random erasing, applied **fresh every
epoch**. Each epoch effectively sees different images, so pre-generating
augmented copies on disk adds little beyond disk usage.

Worse, augmenting *before* splitting leaks near-identical frames into valid and
test, which inflates the scores and hides real failures. So the data here is
split first and augmented only at training time.

If genuinely more data is needed, the options that actually help are more real
images (another Roboflow spill dataset), or raising the augmentation strength —
`--help` is not needed for that, edit the values in `train.py`, they are grouped
together and commented.

## Note on `data.yaml`

The generated yaml deliberately has **no `path:` key**. Ultralytics resolves a
relative `path` against its global `settings['datasets_dir']`, not against the
yaml file, so `path: .` silently points somewhere else entirely. With the key
absent it falls back to the yaml's own folder, which is what makes the dataset
work on any machine.
