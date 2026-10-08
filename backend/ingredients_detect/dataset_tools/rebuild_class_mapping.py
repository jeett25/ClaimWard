"""Rebuild class_mapping.json from whatever base dataset is currently present.

The merged class list is our Roboflow classes (ids 0..n-1, untouched) plus the
FoodSeg103 classes we don't already have (appended after them). That mapping was
originally generated against one Roboflow version, which makes it silently wrong
if you later download a version with different classes -- the base ids would
shift underneath the imported ones.

Run this after downloading the base dataset, before converting FoodSeg. It reads
the real class list from the downloaded data.yaml, so any Roboflow version works.

    python backend/ingredients_detect/dataset_tools/rebuild_class_mapping.py
    python backend/ingredients_detect/dataset_tools/rebuild_class_mapping.py --min-instances 50
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import BASE_DATASET_DIR, CLASS_MAPPING_PATH, FOODSEG_RAW_DIR  # noqa: E402

# Box counts measured by converting the whole of FoodSeg103 once. Used to drop
# classes too sparse to learn, without having to re-run the ~30 min conversion.
FOODSEG_BOX_COUNTS = {
    "candy": 96, "egg tart": 11, "french fries": 271, "chocolate": 204,
    "biscuit": 442, "popcorn": 44, "pudding": 6, "ice cream": 1222, "cake": 653,
    "wine": 167, "milkshake": 127, "coffee": 197, "juice": 214, "milk": 81,
    "tea": 35, "almond": 326, "red beans": 68, "dried cranberries": 128,
    "soy": 54, "walnut": 177, "peanut": 31, "egg": 397, "date": 17,
    "apricot": 55, "cherry": 587, "blueberry": 759, "raspberry": 165,
    "peach": 161, "pear": 69, "fig": 55, "pineapple": 261, "grape": 229,
    "kiwi": 83, "melon": 43, "orange": 385, "watermelon": 81, "steak": 1381,
    "pork": 841, "chicken duck": 1584, "sausage": 452, "fried meat": 318,
    "lamb": 114, "sauce": 1454, "crab": 26, "fish": 441, "shellfish": 96,
    "shrimp": 284, "soup": 101, "bread": 2279, "hanamaki baozi": 34,
    "wonton dumplings": 20, "pie": 693, "tofu": 139, "eggplant": 42,
    "garlic": 165, "cauliflower": 327, "kelp": 6, "seaweed": 26, "rape": 80,
    "ginger": 36, "okra": 42, "pumpkin": 132, "white radish": 86,
    "asparagus": 436, "bamboo shoots": 15, "celery stick": 319,
    "cilantro mint": 1444, "bean sprouts": 49,
}

# FoodSeg names that mean the same thing as one of ours under a different word.
SYNONYMS = {"olives": "olive", "hamburg": "burger"}

# FoodSeg names that are a *more specific* version of something we already own.
# Importing them would create two labels competing for the same object, so each
# is skipped when we own ANY of the classes listed against it.
#
# The meat types (steak, pork, chicken duck, fried meat, lamb) are deliberately
# absent: our only meat class is the generic "meat", and importing the specific
# ones was wanted.
SKIP_IF_WE_HAVE = {
    "cheese butter": ["cheese"],
    "pepper": ["capsicum", "green chillies", "jalapeno"],
    "green beans": ["french beans"],
    "snow peas": ["green peas"],
    "king oyster mushroom": ["mushroom"],
    "shiitake": ["mushroom"],
    "enoki mushroom": ["mushroom"],
    "oyster mushroom": ["mushroom"],
    "white button mushroom": ["mushroom"],
}
JUNK = {"background", "other ingredients"}


def norm(s: str) -> str:
    return s.lower().strip().replace("-", " ")


def load_names(data_yaml: Path) -> list[str]:
    import yaml

    cfg = yaml.safe_load(data_yaml.read_text())
    names = cfg.get("names")
    if isinstance(names, dict):
        names = [names[k] for k in sorted(names)]
    if not names:
        raise SystemExit(f"{data_yaml}: no 'names' entry")
    return names


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-dir", type=Path, default=BASE_DATASET_DIR)
    ap.add_argument("--id2label", type=Path, default=FOODSEG_RAW_DIR / "id2label.json")
    ap.add_argument("--out", type=Path, default=CLASS_MAPPING_PATH)
    ap.add_argument("--min-instances", type=int, default=50,
                    help="drop FoodSeg classes with fewer boxes than this")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    base_yaml = args.base_dir / "data.yaml"
    if not base_yaml.is_file():
        raise SystemExit(
            f"Base dataset data.yaml not found: {base_yaml}\n"
            f"Download it first:\n"
            f"  python backend/ingredients_detect/dataset_tools/download_roboflow.py"
        )
    if not args.id2label.is_file():
        raise SystemExit(
            f"FoodSeg id2label.json not found: {args.id2label}\n"
            f"Download it first:\n"
            f"  python backend/ingredients_detect/dataset_tools/download_foodseg.py"
        )

    base_names = load_names(base_yaml)
    foodseg = {int(k): v.strip() for k, v in json.loads(args.id2label.read_text()).items()}
    base_norm = {norm(n) for n in base_names}

    print(f"Base dataset:  {base_yaml}")
    print(f"  {len(base_names)} classes -> ids 0..{len(base_names) - 1}")
    print(f"FoodSeg103:    {len(foodseg)} classes\n")

    kept: list[tuple[int, str]] = []
    overlap, sparse, ambiguous, unknown = [], [], [], []

    for fs_id, raw in sorted(foodseg.items()):
        name = norm(raw)
        if name in JUNK:
            continue
        if name in base_norm:
            overlap.append(raw)
            continue
        if name in SYNONYMS:
            overlap.append(f"{raw} (= our '{SYNONYMS[name]}')")
            continue
        if name in SKIP_IF_WE_HAVE:
            covered_by = [c for c in SKIP_IF_WE_HAVE[name] if norm(c) in base_norm]
            if covered_by:
                ambiguous.append(f"{raw} (covered by our '{', '.join(covered_by)}')")
                continue
            # We don't own the generic class in this dataset version, so the
            # specific FoodSeg one no longer competes with anything -- import it.

        count = FOODSEG_BOX_COUNTS.get(raw)
        if count is None:
            unknown.append(raw)
        elif count < args.min_instances:
            sparse.append((raw, count))
            continue
        kept.append((fs_id, raw))

    merged_names = list(base_names) + [n for _, n in kept]
    mapping = {str(fs_id): len(base_names) + i for i, (fs_id, _) in enumerate(kept)}

    print(f"--- skipped: already ours ({len(overlap)})")
    print("   ", ", ".join(overlap) or "none")
    print(f"\n--- skipped: too specific vs a generic class we own ({len(ambiguous)})")
    for a in ambiguous:
        print(f"    {a}")
    print(f"\n--- skipped: fewer than {args.min_instances} boxes ({len(sparse)})")
    print("   ", ", ".join(f"{n}({c})" for n, c in sparse) or "none")
    if unknown:
        print(f"\n--- WARNING: no box count on record for {len(unknown)} class(es), kept anyway:")
        print("   ", ", ".join(unknown))

    print(f"\n--- imported ({len(kept)}) -> ids {len(base_names)}..{len(merged_names) - 1}")
    print("   ", ", ".join(n for _, n in kept))

    print(f"\nTOTAL: {len(base_names)} base + {len(kept)} imported = {len(merged_names)} classes")

    if args.dry_run:
        print("\nDry run - class_mapping.json not written.")
        return

    previous = None
    if args.out.is_file():
        try:
            previous = json.loads(args.out.read_text())
        except json.JSONDecodeError:
            pass

    cfg = {
        "source": "AliJkr/FoodSeg103 (semantic masks) -> YOLO boxes",
        "base_dataset_yaml": str(base_yaml.relative_to(base_yaml.parents[2]))
        if len(base_yaml.parents) > 2 else str(base_yaml),
        "base_classes": len(base_names),
        "added_classes": len(kept),
        "total_classes": len(merged_names),
        "min_instances_required": args.min_instances,
        "foodseg_id_to_merged_id": mapping,
        "merged_names": merged_names,
        "dropped_sparse": [{"name": n, "boxes": c} for n, c in sparse],
        "skipped_overlapping": overlap,
        "skipped_ambiguous": ambiguous,
    }
    args.out.write_text(json.dumps(cfg, indent=2))
    print(f"\nWrote {args.out}")

    if previous and previous.get("merged_names") != merged_names:
        old_n = previous.get("total_classes", "?")
        print(f"\n*** The class list CHANGED (was {old_n} classes, now {len(merged_names)}).")
        print("    Any FoodSeg labels converted with the old mapping are now wrong.")
        print("    Delete the merged dataset and convert again:")
        print("      rm -rf data/ingredients_merged      (Windows: rmdir /s /q data\\ingredients_merged)")
        print("      python backend/ingredients_detect/dataset_tools/foodseg_to_yolo.py")
        print("      python backend/ingredients_detect/dataset_tools/build_merged_dataset.py")


if __name__ == "__main__":
    main()
