"""One-off: rename raw order folders to O001.. and their photos to O001_I001..

Only needed when adding new raw orders. Run it BEFORE step1_metadata.py, and
note it renames every folder under data/siamese/orders/ in sorted order, so a
new folder that sorts before existing ones shifts their ids.

    python backend/siamese/rename.py
"""
from pathlib import Path
import pandas as pd

# ============================================================
# CONFIG -- derived from this file, so it runs from any folder
# ============================================================

SIAMESE_DIR = Path(__file__).resolve().parent
ROOT_DIR = SIAMESE_DIR.parents[1]
DATASET_DIR = ROOT_DIR / "data" / "siamese" / "orders"
OUTPUT_DIR = SIAMESE_DIR / "data"

IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".webp"
}

# ============================================================
# GET ORDER FOLDERS
# ============================================================

order_folders = sorted(
    [
        p for p in DATASET_DIR.iterdir()
        if p.is_dir()
    ],
    key=lambda x: x.name.lower()
)

print(f"Found {len(order_folders)} folders")

mapping = []

# ============================================================
# STEP 1: RENAME FOLDERS TEMPORARILY
# ============================================================

# Temporary names avoid collisions while renaming
temp_folders = []

for idx, old_folder in enumerate(order_folders, start=1):

    temp_name = f"__TEMP_{idx:03d}"
    temp_path = DATASET_DIR / temp_name

    old_folder.rename(temp_path)

    temp_folders.append(temp_path)

# ============================================================
# STEP 2: RENAME TO FINAL ORDER IDs
# ============================================================

for order_idx, temp_folder in enumerate(temp_folders, start=1):

    order_id = f"O{order_idx:03d}"

    final_folder = DATASET_DIR / order_id

    temp_folder.rename(final_folder)

    # --------------------------------------------------------
    # FIND IMAGES
    # --------------------------------------------------------

    images = sorted(
        [
            p for p in final_folder.iterdir()
            if p.is_file()
            and p.suffix.lower() in IMAGE_EXTENSIONS
        ],
        key=lambda x: x.name.lower()
    )

    print(f"{order_id}: {len(images)} images")

    # --------------------------------------------------------
    # TEMP RENAME IMAGES FIRST
    # --------------------------------------------------------

    temp_images = []

    for image_idx, image_path in enumerate(images, start=1):

        temp_name = f"__IMG_TEMP_{image_idx:03d}{image_path.suffix.lower()}"
        temp_path = final_folder / temp_name

        old_name = image_path.name

        image_path.rename(temp_path)

        temp_images.append({
            "temp_path": temp_path,
            "old_name": old_name
        })

    # --------------------------------------------------------
    # FINAL IMAGE RENAME
    # --------------------------------------------------------

    for image_idx, item in enumerate(temp_images, start=1):

        temp_path = item["temp_path"]
        old_name = item["old_name"]

        extension = temp_path.suffix.lower()

        image_id = f"{order_id}_I{image_idx:03d}"

        new_name = f"{image_id}{extension}"

        new_path = final_folder / new_name

        temp_path.rename(new_path)

        mapping.append({
            "order_id": order_id,
            "image_id": image_id,
            "old_filename": old_name,
            "new_filename": new_name,
            "new_path": new_path.relative_to(ROOT_DIR).as_posix()
        })

# ============================================================
# SAVE MAPPING CSV
# ============================================================

mapping_df = pd.DataFrame(mapping)

mapping_path = OUTPUT_DIR / "rename_mapping.csv"

mapping_df.to_csv(
    mapping_path,
    index=False
)

# ============================================================
# SUMMARY
# ============================================================

print("\n======================================")
print("RENAMING COMPLETE")
print("======================================")

print("Orders:", mapping_df["order_id"].nunique())
print("Images:", len(mapping_df))
print("Mapping CSV:", mapping_path)

print("\nFirst few mappings:")
print(mapping_df.head(10).to_string(index=False))