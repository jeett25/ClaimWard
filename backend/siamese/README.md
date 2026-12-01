# DeliveryGuard — package verifier (DINOv2)

Compares the restaurant's reference photo of a package with the customer's
photo and decides whether the package's **condition changed** in between.
No network is trained: DINOv2 is used as a frozen feature extractor, and a
3-input logistic regression with a threshold makes the decision.

How to refit it: [RETRAIN.md, Part 2](../../docs/RETRAIN.md#part-2--package-verifier-siamese).

## Files

| file | purpose |
|---|---|
| `package_verifier.py` | **the core**: paths, model, preprocessing, the three similarities, scoring. Used by the app and by every step below |
| `step1_metadata.py` | list photos → `data/image_metadata.csv` |
| `step2_pairs.py` | reference-style pairs → `data/pairs.csv` |
| `step3_features.py` | DINOv2 features → `data/dinov2_features.pt` (gitignored cache) |
| `step4_scores.py` | three similarities per pair → `data/pair_scores.csv` |
| `step5_fit.py` | leave-one-order-out validation + final fit → `data/hybrid_config.json` |
| `rename.py` | one-off: normalise raw folder and photo names |

The app reads only `package_verifier.py` and `data/hybrid_config.json`.

## What changed from the first version, and why

The first verifier caught 83% of changed packages but passed only 53% of
untouched ones. Analysing its saved scores showed these causes:

1. **Fitted on the wrong question.** Half of its "same" pairs were
   damaged↔damaged, which the app never sees: the reference is always intact.
   On reference-style pairs the patch signal separates better (AUC 0.738 vs
   0.681), yet the fit gave the global signal 65% of the weight. Pairs are now
   intact↔intact (same) and intact↔damaged (changed) only.
2. **Damage averaged away.** The patch score averaged the best match over all
   256 patches, so a torn corner on 5% of the photo barely moved it. A third
   score, `patch_worst`, averages only the worst-matching 10% of patches.
3. **Detail thrown out.** Images were shrunk to 256 px and centre-cropped to
   224, which cuts off the edges of the package. They now go in at 448 px on the
   longer side, aspect ratio kept, nothing cropped.
4. **Phone rotation ignored.** EXIF orientation wasn't applied, so a photo
   stored sideways reached the model sideways. Fixed in `load_image`.
5. **Smaller model.** ViT-S/14 → ViT-B/14 with registers, which gives cleaner
   patch features.
6. **Preprocessing copied into five files.** Any edit to one copy silently
   invalidated the fitted threshold. Everything now comes from
   `package_verifier.py`, and the config records the model, image size and
   features it was fitted with. The verifier refuses a config that disagrees.
7. **Paths tied to one machine.** Scripts used paths relative to the folder
   they were run from, and the CSVs held Windows paths (`Dataset\O001\...`).
   Paths are now derived from each file's location and stored as
   forward-slash paths relative to the repo root.

## Limits to keep in mind

- **10 orders is very little.** Per-order AUC ranged from 0.37 to 0.96 with the
  old features. Expect numbers to move as orders are added; more orders is
  worth more than any setting.
- **Viewpoint matters more than damage.** Two photos of the same untouched
  package scored only ~0.57 global similarity. Consistent angles and plain
  backgrounds for reference and customer photos would help as much as the
  model.
- **The threshold is chosen on held-out scores and reported on them**, so the
  thresholded numbers are slightly optimistic. The AUC is the fairer headline.
