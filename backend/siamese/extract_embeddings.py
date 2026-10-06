from pathlib import Path
import pandas as pd
import torch
from PIL import Image
from torchvision import transforms
from tqdm import tqdm

# ============================================================
# CONFIG
# ============================================================

METADATA_PATH = Path("data/image_metadata.csv")
OUTPUT_PATH = Path("data/dinov2_embeddings.pt")

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")

print("Using device:", DEVICE)

if DEVICE.type == "cuda":
    print("GPU:", torch.cuda.get_device_name(0))

# ============================================================
# LOAD METADATA
# ============================================================

df = pd.read_csv(METADATA_PATH)

print(f"Images found in metadata: {len(df)}")
print(f"Orders: {df['order_id'].nunique()}")

# ============================================================
# LOAD DINOv2 MODEL
# ============================================================

print("\nLoading DINOv2 ViT-S/14...")

model = torch.hub.load(
    "facebookresearch/dinov2",
    "dinov2_vits14"
)

model = model.to(DEVICE)
model.eval()

print("DINOv2 loaded successfully.")

# ============================================================
# IMAGE PREPROCESSING
# ============================================================

transform = transforms.Compose([
    transforms.Resize(256),

    transforms.CenterCrop(224),

    transforms.ToTensor(),

    transforms.Normalize(
        mean=[0.485, 0.456, 0.406],
        std=[0.229, 0.224, 0.225]
    )
])

# ============================================================
# EXTRACT EMBEDDINGS
# ============================================================

embeddings = {}

print("\nExtracting embeddings...\n")

with torch.no_grad():

    for _, row in tqdm(
        df.iterrows(),
        total=len(df),
        desc="Processing images"
    ):

        image_id = row["image_id"]
        image_path = Path(row["image_path"])

        # ----------------------------------------------------
        # CHECK IMAGE EXISTS
        # ----------------------------------------------------

        if not image_path.exists():
            print(f"\nWARNING: Image not found: {image_path}")
            continue

        # ----------------------------------------------------
        # LOAD IMAGE
        # ----------------------------------------------------

        image = Image.open(image_path).convert("RGB")

        # ----------------------------------------------------
        # PREPROCESS
        # ----------------------------------------------------

        image_tensor = transform(image)

        # Add batch dimension
        # [3, 224, 224] -> [1, 3, 224, 224]
        image_tensor = image_tensor.unsqueeze(0)

        image_tensor = image_tensor.to(DEVICE)

        # ----------------------------------------------------
        # DINOv2 FEATURE EXTRACTION
        # ----------------------------------------------------

        embedding = model(image_tensor)

        # Remove batch dimension
        embedding = embedding.squeeze(0)

        # Move to CPU before saving
        embedding = embedding.cpu()

        embeddings[image_id] = {
            "embedding": embedding,
            "order_id": row["order_id"],
            "state": row["state"],
            "image_path": str(image_path)
        }

# ============================================================
# SAVE EMBEDDINGS
# ============================================================

torch.save(
    embeddings,
    OUTPUT_PATH
)

# ============================================================
# SUMMARY
# ============================================================

print("\n======================================")
print("EMBEDDING EXTRACTION COMPLETE")
print("======================================")

print(f"Expected images: {len(df)}")
print(f"Embeddings created: {len(embeddings)}")

if len(embeddings) > 0:

    first_key = next(iter(embeddings))

    first_embedding = embeddings[first_key]["embedding"]

    print(f"\nEmbedding dimension: {first_embedding.shape}")
    print(f"Example image ID: {first_key}")

print("\nSaved to:")
print(OUTPUT_PATH)

# ============================================================
# GPU MEMORY INFO
# ============================================================

if DEVICE.type == "cuda":

    allocated = torch.cuda.memory_allocated() / (1024 ** 2)
    reserved = torch.cuda.memory_reserved() / (1024 ** 2)

    print("\nGPU memory:")
    print(f"Allocated: {allocated:.2f} MB")
    print(f"Reserved:  {reserved:.2f} MB")