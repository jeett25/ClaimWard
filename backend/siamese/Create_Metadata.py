from pathlib import Path
import pandas as pd

# ============================================================
# CONFIG
# ============================================================

DATASET_DIR = Path("../../data/siamese/orders")
OUTPUT_CSV = Path("data") / "image_metadata.csv"

IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".webp"
}

# ============================================================
# CREATE METADATA
# ============================================================

rows = []

order_folders = sorted(
    [p for p in DATASET_DIR.iterdir() if p.is_dir()],
    key=lambda x: x.name
)

for order_folder in order_folders:

    order_id = order_folder.name

    images = sorted(
        [
            p for p in order_folder.iterdir()
            if p.is_file()
            and p.suffix.lower() in IMAGE_EXTENSIONS
        ],
        key=lambda x: x.name
    )

    print(f"{order_id}: {len(images)} images")

    # Safety check
    if len(images) != 10:
        print(
            f"WARNING: {order_id} has {len(images)} images "
            f"instead of 10."
        )

    for idx, image_path in enumerate(images, start=1):

        # First 5 = intact
        # Last 5 = damaged
        if idx <= 5:
            state = "intact"
        else:
            state = "damaged"

        image_id = image_path.stem

        rows.append({
            "image_id": image_id,
            "order_id": order_id,
            "state": state,
            "image_path": str(image_path)
        })

# ============================================================
# SAVE CSV
# ============================================================

df = pd.DataFrame(rows)

df.to_csv(
    OUTPUT_CSV,
    index=False
)

# ============================================================
# SUMMARY
# ============================================================

print("\n======================================")
print("METADATA CREATED")
print("======================================")

print(f"Total images: {len(df)}")
print(f"Total orders: {df['order_id'].nunique()}")

print("\nState counts:")
print(df["state"].value_counts())

print("\nCSV saved at:")
print(OUTPUT_CSV)

print("\nFirst 15 rows:")
print(df.head(15).to_string(index=False))