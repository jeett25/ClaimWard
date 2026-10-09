# Training results

Plots and metrics from the runs that produced the deployed models. `runs/` is
gitignored (it holds checkpoints and is rebuilt by every training run), so the
small artefacts worth keeping are copied here by hand.

Upload from the training machine, per model:

| from `runs/<model>/<run>/` | what it shows |
|---|---|
| `results.png` | loss and mAP curves across epochs |
| `results.csv` | the same numbers, per epoch |
| `confusion_matrix.png` | which classes get mistaken for which |
| `args.yaml` | every hyperparameter the run used |

Suggested layout:

```
docs/training_results/
├── ingredients_yolov11s_food_v2/     104 classes, 8.2 h, early-stopped at ~106
└── spillage_yolov11s_spill_v1/       2 classes
```

## Recorded results

**Ingredients** (`yolov11s_food_v2`, 104 classes, test split)

| metric | value |
|---|---|
| mAP@50 | 0.4304 |
| mAP@50-95 | 0.3228 |
| precision | 0.4960 |
| recall | 0.4364 |

Averaged over all 104 classes, which understates it: restricted to classes with
100+ test instances the mean mAP50-95 is **0.408**, and 24 classes have fewer
than 10 test instances, where a single hit or miss swings the score wildly.

By origin: original Roboflow classes **0.345**, imported FoodSeg classes
**0.301**. Strongest are the Indian dishes the product actually cares about --
noodles 0.90, Sambhar 0.79, vada sambhar 0.78, Medu Vada 0.72.

A 20-epoch mosaic-free fine-tune was tried and scored *worse* (0.3142), so the
original weights are the deployed ones.

**Spillage** (`yolov11s_spill_v1`, 2 classes, test split): mAP@50 ≈ **0.98**.
