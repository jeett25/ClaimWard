# Foreign-object detection (planned — not yet built)

Fourth model: detect foreign objects in food — insects, hair, plastic, stones,
anything that should not be in a delivered order.

**Status: placeholder.** No data collected, no classes decided yet.

## Decisions already made

Kept as its **own model** rather than a third class in `spillage_detect`,
because of a labelling trap: every image in the spillage dataset carries a
`neat` or `spill` box over the food. Foreign-object photos labelled with only a
foreign-object box would leave that food unlabelled, and YOLO treats unlabelled
pixels as background — teaching the model that neat-looking food *is*
background, which degrades the `neat` class.

A separate model has no such constraint. It also lets us raise `imgsz` for small
objects (a cockroach may be 30–60 px, while spills are large regions), and
retrain on its own as data arrives.

## Still to decide

- **Class list.** Deferred. The likely starting point is a single generic
  `foreign_object` class, since splitting scarce data across cockroach/fly/hair/
  plastic means none of them train well. Can be split later if data allows.
- **Data sources.** Real "foreign object in food" photos are hard to find.
  Worth considering copy-paste synthesis (compositing insect cutouts onto clean
  food images) to multiply a small real set.
  **If synthesis is used, validation and test sets must contain real photos
  only** — otherwise the metrics measure pasted objects, not real ones.

## When built

Mirror `backend/spillage_detect/`: `config.py`, `*_core.py`, `train.py`,
`evaluate.py`, `predict.py`, `dataset_tools/prepare_dataset.py`. The shared
helpers in `backend/yolo_common.py` (device pick, dataset preflight) are
model-agnostic and can be reused as-is.
