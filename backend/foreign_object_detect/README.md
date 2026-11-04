# Foreign-object detection (safe_food / insect / foreign_object)

YOLOv11 detector for the complaint workflow: **is there something in this food
that should not be there?** Three classes:

| class | meaning |
|---|---|
| `safe_food` | food with nothing wrong in it |
| `insect` | cockroach, fly, ant, ... |
| `foreign_object` | hair, plastic, stone, metal, anything else |

The verdict is **CONTAMINATED** if any `insect` or `foreign_object` box is found
(regardless of `safe_food` boxes elsewhere on the plate), **SAFE** if only
`safe_food` is found, and **INCONCLUSIVE** if nothing is.

Built to mirror `backend/spillage_detect/`: same training recipe and defaults
(YOLOv11s, 768 px, 250 epochs, patience 50, batch 10), same portable-path rules,
same preflight validation.

## Files

| file | purpose |
|---|---|
| `config.py` | paths, derived from the repo layout; expected class names |
| `foreign_core.py` | inference logic and verdict for the app (no UI imports) |
| `train.py` | training, same hyperparameters as the spillage model |
| `evaluate.py` | test-split metrics + confusion matrix |
| `predict.py` | single-image verdict from the command line |
| `dataset_tools/prepare_dataset.py` | leak-free 80/10/10 re-split of the augmented export |

## Data

The Roboflow export (YOLO format, **with augmentation applied**) goes in
`data/foreign_object/`, laid out as Roboflow ships it:

```
data/foreign_object/
├── data.yaml
├── train/images, train/labels
├── valid/images, valid/labels
└── test/images,  test/labels
```

The class names in its `data.yaml` must be exactly `safe_food`, `insect`,
`foreign_object` (any order). `prepare_dataset.py` stops with an explanation if
they are not.

## Usage

```bash
python backend/foreign_object_detect/dataset_tools/prepare_dataset.py --dry-run
python backend/foreign_object_detect/dataset_tools/prepare_dataset.py
python backend/foreign_object_detect/train.py
python backend/foreign_object_detect/evaluate.py --weights runs/foreign_object/yolov11s_foreign_v1/weights/best.pt
python backend/foreign_object_detect/train.py --deploy-only

# single image
python backend/foreign_object_detect/predict.py some_photo.jpg
```

## Why the split groups by photo

Roboflow augmentation writes several copies of each training photo, named
`<photo>_jpg.rf.<hash>.jpg`. Splitting those files individually would put a
photo in train and its flipped copy in test, and the test score would measure
memory, not detection.

`prepare_dataset.py` groups files by the part before `.rf.` and splits whole
photos 80/10/10, stratified on which classes each photo contains and seeded
(`--seed 42`) so every machine gets the identical split. Train keeps every copy;
valid and test keep one image per photo, preferring an original from
Roboflow's own valid/test split. Output goes to `data/foreign_object_prepared/`,
leaving the export untouched.

With 266 photos, the test split is about 27 images. One wrong image moves test
mAP by roughly 4 points, so compare runs on the confusion matrix, not on the
second decimal of mAP.

## Why its own model

Kept separate from `spillage_detect` because every spillage image carries a
`neat` or `spill` box over the food. Foreign-object photos labelled only with
the contaminant would leave that food unlabelled, and YOLO treats unlabelled
pixels as background, which would degrade `neat`. A separate model has no such
constraint and can be retrained on its own as data arrives.

## Possible next steps

- Small objects (a hair, a 30 px insect) are where this model will struggle.
  If recall on `insect`/`foreign_object` is poor, try `--imgsz 1024` (and the
  same value in `evaluate.py`, `predict.py` and the app slider).
- If real contamination photos stay scarce, copy-paste synthesis (insect
  cutouts composited onto clean food) can multiply the training set. Keep
  valid and test **real photos only**, or the metrics measure pasted objects.
