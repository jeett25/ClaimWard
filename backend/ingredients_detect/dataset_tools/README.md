# Ingredient dataset tools

Scripts for preparing the ingredient-detection dataset, ported from the original
Colab notebook and made portable. Every path is derived from the repo root, so
these run unchanged on any machine that has the project checked out.

| script | what it does |
|---|---|
| `download_roboflow.py` | pull the original dataset from Roboflow (API key from env) |
| `download_foodseg.py` | fetch the FoodSeg103 parquet files (~1.2 GB, resumable) |
| `rebuild_class_mapping.py` | regenerate `class_mapping.json` from the base dataset actually downloaded |
| `analyze_dataset.py` | image/label counts, box-vs-polygon audit, per-class balance |
| `fix_labels.py` | polygon → box conversion + duplicate removal, with backup |
| `foodseg_to_yolo.py` | FoodSeg103 masks → YOLO boxes for the 68 imported classes |
| `build_merged_dataset.py` | combine both datasets, write `data.yaml`, audit the result |
| `class_mapping.json` | the 121-class mapping used by the last two scripts |

## Full pipeline

```bash
export ROBOFLOW_API_KEY=your_key_here

# 1. original dataset  (--list first if unsure which project is current)
python backend/ingredients_detect/dataset_tools/download_roboflow.py --list
python backend/ingredients_detect/dataset_tools/download_roboflow.py --project fraud-v2-gcy48 --version 6

# 2. check what arrived
python backend/ingredients_detect/dataset_tools/analyze_dataset.py

# 3. only if step 2 reports polygons or duplicates
python backend/ingredients_detect/dataset_tools/fix_labels.py --dry-run
python backend/ingredients_detect/dataset_tools/fix_labels.py

# 4. FoodSeg103: download ~1.2 GB of parquet, then convert
#    (pure Python, so the same command works on Windows/macOS/Linux;
#     re-run it to resume - completed files are skipped)
python backend/ingredients_detect/dataset_tools/download_foodseg.py
# only if the download warned that the class list changed:
# python backend/ingredients_detect/dataset_tools/rebuild_class_mapping.py
python backend/ingredients_detect/dataset_tools/foodseg_to_yolo.py

# 5. merge + audit
python backend/ingredients_detect/dataset_tools/build_merged_dataset.py

# 6. train, then evaluate
python backend/ingredients_detect/train.py
python backend/ingredients_detect/evaluate.py
```

## Why this isn't a plain class-id offset

The usual way to merge two YOLO datasets is to shift the second one's ids by the
size of the first (`new_id = old_id + 53`). That only works when the class sets
are disjoint — and these overlap heavily: 25 FoodSeg103 classes are things we
already have (apple, tomato, rice, onion, `olives`→olive, `hamburg`→burger, …).
A blind offset would create two "apple" classes and split the model's training
signal between them.

So the mapping is **name-based** instead, in `class_mapping.json`:

| | |
|---|---|
| ids 0–52 | our original classes, **completely untouched** |
| ids 53–120 | the 68 imported FoodSeg103 classes |
| skipped | 36 classes: 25 we already own, 9 ambiguous, 2 junk (`background`, `other ingredients`) |

Because nothing is renumbered, **the original label files are copied verbatim** —
there is no rewriting step that could corrupt existing annotations.

Skipped as already covered by a generic class we own: `cheese butter` (→cheese),
`pepper` (→capsicum/green chillies/jalapeno), `green beans` (→french beans),
`snow peas` (→green peas), and the 5 specific mushroom types (→mushroom).
The 5 specific meat types (steak, pork, chicken duck, fried meat, lamb) **are**
imported, since we only had a generic `meat`.

## Known limitation: semantic masks, not instances

FoodSeg103 is a *semantic* segmentation dataset — all pixels of a class share one
label, with no per-object separation. We split each class's mask into
disconnected blobs, which recovers genuinely separate items (six blueberries →
six boxes) but **cannot** separate touching ones (a pile of fries → one box).

Practical effect: discrete items count well; piled or spread foods (fries, rice,
sauce) get one region box. Our original Roboflow classes are unaffected.

## Splits

FoodSeg103 ships only train and validation. A deterministic half of its
validation images is routed to `test` (`--test-frac`, default 0.5) so the test
set covers all 121 classes rather than only the original 53. The routing hashes
the filename, so it is stable across reruns and independent of row order.

```
data/ingredients_merged/
├── train/{images,labels}    original train  +  FoodSeg train
├── valid/{images,labels}    original valid  +  FoodSeg validation (half)
├── test/{images,labels}     original test   +  FoodSeg validation (other half)
└── data.yaml                121 classes, paths relative to itself
```

## Notes

- `pip install roboflow` is only needed for step 1; it is not in the default
  `requirements.txt`.
- Never hardcode the Roboflow API key — this repo is public on GitHub.
- Going from 53 to 121 classes changes the detection head, so the existing
  `best.pt` head can't be reused. `train.py` starts from COCO-pretrained
  `yolo11s.pt` by default.
