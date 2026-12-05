# Phase 4 — Ingredient class-set decision

**Status: DRAFT FOR MARKUP.** Nothing here is settled. Mark each row and hand it
back; the agreed result becomes the class list the Kaggle retrain uses, and the
basis for regenerating `backend/ingredients_detect/classes.yaml`.

The `count` column is filled from Roboflow's **Classes & Tags** page, not from
an export. Everything else is decidable now.

> ### ⚠️ v6 was a stale snapshot — superseded by **v7** (2026-12-05)
>
> Notebook 0 pulled `fraud-v2-gcy48` **v6** and found classes with *zero*
> boxes that the live dataset has real annotations for: `noodles` 83 → **0**,
> `cabbage` 36 → 0, `avocado` 34 → 0, `green chillies` 76 → 4, `rasgulla`
> 70 → 14, `jalebi` 63 → 11, `pomogranate` 50 → 2. v6 was generated
> **2026-05-14** and annotation continued after it; 1,309 images in the dataset
> against 1,108 source photos in v6.
>
> This also resolves a contradiction: `training_results/README.md` records
> **noodles as the strongest class at 0.90**, which v6 cannot explain because it
> has no noodles boxes. The deployed model was trained on a later export than
> the one the repo's `data.yaml` names.
>
> **v7** was created 2026-12-05: 1,309 images · 53 classes · 0 unannotated ·
> split **916 / 196 / 197** (70/15/15, against v6's 95/6/6) · **Resize: Fit
> within 640×640** (v6 stretched, which squashed the aspect ratio while
> Ultralytics letterboxes at inference — a geometry mismatch present since the
> start) · **Augmentation: off** (Ultralytics already applies flips, HSV,
> rotation, scale, mosaic fresh every epoch, so the static copies bought no
> variety and caused the leakage hazard).
>
> **Consequence:** mAP 0.43 is not a comparable baseline — it came from an
> export we cannot identify, on different geometry. The new number stands on its
> own, with the task-level metrics as the headline, which was the plan anyway.

---

## The two rules that constrain this

**1. The database stores class *names*, not indices.**
`menu_item_detection_mappings.expected_ingredient_or_class` is `String(100)`.
So dropping or renaming a class is safe *iff* no mapping uses that name — a
removed name then fails `detector_classes.is_valid_class()` loudly rather than
silently pointing at a different ingredient. **The 31 mapped names below are
therefore hard constraints.** Index stability only matters for `classes.yaml`
agreeing with `best.pt`, and that file is regenerated from the weights.

**2. Labelling is hierarchical, by design.**
A dish gets its own box *and* its components get theirs: `vada sambhar` +
`Medu Vada` + `Sambhar`; `pizza` + `cheese` + `capsicum` + `onion`;
`burger` + `bun` + `patty` + `lettuce`. This is what lets "I ordered 2 plates of
vada sambhar" count whole dishes while "I didn't get the sambhar" checks a
component. Composite classes are **not** duplicates and are not candidates for
removal.

> ⚠️ **The consistency of (2) is unverified and is the biggest open risk.**
> If only a fraction of `pizza` images also carry `cheese` boxes, the model is
> trained on contradictory supervision: pizza-with-cheese sometimes has no
> cheese. That teaches it to suppress the component detections the absence rule
> depends on, causing false `MISSING` findings on honest orders. Notebook 0
> measures it as a co-occurrence rate per dish→component pair. **If this comes
> back low, fixing the annotation is worth more than any hyperparameter on this
> page.**

---

## A. Base-53 — keep (hard constraint: a mapping uses the name)

Removing any of these breaks a seeded menu item. Listed for completeness; the
count still matters, because a mapped class with too few instances is an
*unverifiable menu mapping* — a limitation to document, not a class to delete.

| class | role | count | note |
|---|---|---|---|
| Medu Vada | PRIMARY | | strongest class in the v2 results (0.72) |
| Sambhar | presence-only | | 0.79 in v2 |
| bun | mapped | | merge target for FoodSeg `bread` — see §D |
| burger | PRIMARY | | dish-level box |
| cabbage | removable, presence | | |
| capsicum | removable, presence | | |
| carrot | removable, presence | | |
| cashew | mapped | | Kaju Katli component |
| cheese | removable, presence | | |
| cucumber | removable, presence | | |
| curd | removable, presence | | |
| daal | presence-only | | |
| green peas | removable, presence | | |
| gulabjamun | PRIMARY | | single-ingredient dish, drives the absence-rule edge case |
| jalebi | PRIMARY | | |
| kajukatli | PRIMARY | | |
| lettuce | removable, presence | | |
| noodles | PRIMARY | | strongest class in v2 (0.90) |
| onion | removable, presence | | |
| paneer | PRIMARY, removable | | merge target for FoodSeg `tofu` — see §D ⚠️ |
| paneer tikka | PRIMARY | | |
| pasta | PRIMARY | | |
| pizza | PRIMARY | | dish-level box |
| pulao | PRIMARY | | |
| rasgulla | PRIMARY | | |
| rice | presence-only | | |
| roti | mapped | | |
| salad | PRIMARY, removable | | composite dish-level box |
| spring onion | removable, presence | | |
| thali | PRIMARY | | composite dish-level box |
| tomato | removable, presence | | |

## B. Base-53 — recommend KEEP, not currently mapped

These complete the hierarchy or supply the exclusion vocabulary. The exclusion
check is the only verdict in the system that doesn't depend on proving absence,
so it is the highest-confidence path you have — and it needs the words to exist.

| class | why keep | count | your call |
|---|---|---|---|
| vada sambhar | dish-level box for the Medu Vada combo. **See §F — the menu does not currently use it** | | |
| patty | real burger component, sits under `burger` | | |
| sabji | thali component. The Royal Thali description says "spiced sabji" | | |
| papad | thali component | | |
| mushroom | **Farmhouse Pizza's description promises mushrooms and the mapping has none** — a live product hole | | |
| olive | classic pizza topping, natural exclusion | | |
| jalapeno | classic topping, natural exclusion | | |
| corn | common pizza/salad topping, natural exclusion | | |
| green chillies | ubiquitous Indian garnish; "no chillies" is a real exclusion | | |
| potato | core Indian ingredient; Crispy Veg Burger's description says "potato patty" | | |
| meat | merge target for the FoodSeg meats — see §D. Gives non-veg headroom | | |
| lemon | thali garnish. Borderline: small object, likely weak | | |
| green chutney | thali/vada accompaniment. Borderline: a smear of paste is hard to box | | |

## C. Base-53 — recommend REMOVE

No dish uses them, no realistic delivery complaint reaches them, and each one
dilutes the macro average while competing for detections.

| class | why remove | count | your call |
|---|---|---|---|
| apple | fruit, off-menu | | |
| avocado | fruit, off-menu | | |
| banana | fruit, off-menu | | |
| mango | fruit, off-menu | | |
| strawberry | fruit, off-menu | | |
| pomogranate | fruit, off-menu — **and misspelled**, which surfaces in the restaurant's ingredient picker | | |
| broccoli | off-menu, not Indian. See `cauliflower` in §E instead | | |
| french beans | off-menu, visually indistinct | | |
| basil | Italian herb; the pasta description says "garden herbs" but nothing maps it | | |

## D. FoodSeg — MERGE into a base class (your instruction)

This resolves the collisions by consolidation rather than by discarding data,
and keeps the image volume the paper needs.

| FoodSeg class | merge into | count | your call |
|---|---|---|---|
| tofu | **paneer** ⚠️ gated on §G | | |
| bread | **bun** ⚠️ gated on §G | | |
| steak | meat | | |
| pork | meat | | |
| chicken duck | meat | | |
| sausage | meat | | |
| fried meat | meat | | |
| lamb | meat | | |

**Open question — seafood.** You said "meat includes everything a meat can
have". `fish`, `shellfish` and `shrimp` are the edge: folding them into `meat`
makes "I ordered chicken and got fish" unverifiable. **Recommendation: a second
class `seafood` taking all three**, rather than one `meat` bucket or three
separate classes.

## E. FoodSeg — recommend KEEP as new standalone classes

These add genuine delivery-menu vocabulary that base-53 lacks.

| class | why | count | your call |
|---|---|---|---|
| french fries | the obvious burger side; a strong candidate for a new menu item | | |
| egg | egg curry, egg in biryani — very relevant, currently absent | | |
| cauliflower | gobi. Indian-relevant in a way `broccoli` is not | | |
| cake | plausible dessert delivery item | | |
| ice cream | plausible dessert delivery item | | |
| cilantro mint | coriander garnish is ubiquitous. Keep separate from `green chutney` (leaf vs paste) | | |
| garlic | borderline: relevant, but rarely a discrete visible object | | |

## F. FoodSeg — recommend REMOVE (35 classes)

**Fruit (12):** apricot, cherry, blueberry, raspberry, peach, pear, fig,
pineapple, grape, kiwi, orange, watermelon — same reasoning as §C.

**Beverages (5):** wine, juice, coffee, milkshake, milk — a beverage complaint
is about spillage or a missing container, not ingredient detection. `wine` also
has no place in the product.

**Packaged confectionery (3):** candy, chocolate, biscuit — packaged goods, not
plated food.

**Nuts & dry fruit (4):** almond, walnut, dried cranberries, soy — `cashew` is
kept because Kaju Katli maps to it; the siblings add nothing.

**Off-menu vegetables (5):** pumpkin, white radish, asparagus, celery stick,
rape.

**Would corrupt a kept class if merged (4):**
- `soup` → merging into `daal` would corrupt daal
- `red beans` → rajma is a daal, but the FoodSeg class is loose beans, not curry
- `sauce` → visually far too heterogeneous to be one class
- `pie` → off-menu

**Already handled (2):** `pepper`, `other ingredients` and similar were in the
36 names the import already skipped as overlapping.

---

## G. ⚠️ Blocking audit: the merge can silently break counting

`§2.4` of `ML_RETRAINING_NOTES.md` is now **on the critical path**, not optional.

FoodSeg boxes are derived from segmentation masks. If a mask covering six tofu
cubes collapses into **one** box, then merging `tofu` → `paneer` teaches the
model that six paneer cubes are one object. The decision engine pays
**proportional refunds computed from counts**, so that doesn't just lower a
metric — it changes what the system pays out.

Notebook 0 measures it directly, per merge pair:

- boxes-per-image for FoodSeg `tofu` vs base `paneer`
- median box area as a fraction of image area, same comparison

If FoodSeg `tofu` averages ~1 box at 40% of the frame while base `paneer`
averages ~6 boxes at 3%, **the merge is rejected** and `tofu` is removed
instead. Same test for `bread` → `bun`. The meat merges are lower risk, because
`meat` is unmapped and nothing counts it.

---

## H. Seed-data follow-ups this decision implies

Not ML changes, but they fall out of the hierarchy you described and belong in
the same phase:

1. **`Medu Vada Sambhar Combo` maps to components only** —
   `[("Medu Vada", 2), ("Sambhar", 1)]`, primary `Medu Vada`. Your intent ("2
   plates of vada sambhar should count 2 dishes") wants
   `("vada sambhar", 2)` as the primary, with the components beneath it. **This
   is the one dish where the hierarchy is half-wired.**
2. **Farmhouse Pizza promises mushrooms with no `mushroom` mapping** (§B).
3. **Royal Thali promises sabji with no `sabji` mapping**, and no `papad`.
4. `pomogranate` reaches the restaurant picker misspelled (§C).

---

## Running total, if every recommendation is taken as-is

| | |
|---|---|
| Base kept (§A + §B) | 44 |
| FoodSeg merged away (§D) | 8–11 → 0 new ids |
| FoodSeg kept as new (§E) | 7 |
| **Final class count** | **~51**, down from 104 |
| FoodSeg images retained | only those containing a kept or merged class |

Keeping the merged FoodSeg images puts the run at roughly **3–5 h at 640px**
rather than the 8.2 h the 768px/104-class run took — still inside one Kaggle
commit session.
