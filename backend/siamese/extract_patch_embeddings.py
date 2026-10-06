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

OUTPUT_PATH = Path(
    "data/dinov2_patch_embeddings.pt"
)

DEVICE = torch.device(
    "cuda" if torch.cuda.is_available() else "cpu"
)

print("Using device:", DEVICE)

if DEVICE.type == "cuda":
    print(
        "GPU:",
        torch.cuda.get_device_name(0)
    )


# ============================================================
# LOAD METADATA
# ============================================================

df = pd.read_csv(METADATA_PATH)

print(
    f"Images found in metadata: {len(df)}"
)

print(
    f"Orders: {df['order_id'].nunique()}"
)


# ============================================================
# LOAD DINOv2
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
# EXTRACT PATCH TOKENS
# ============================================================

patch_embeddings = {}

print("\nExtracting patch embeddings...\n")

with torch.no_grad():

    for _, row in tqdm(
        df.iterrows(),
        total=len(df),
        desc="Processing images"
    ):

        image_id = row["image_id"]

        image_path = Path(
            row["image_path"]
        )

        # ----------------------------------------------------
        # CHECK PATH
        # ----------------------------------------------------

        if not image_path.exists():

            print(
                f"\nWARNING: Image not found: "
                f"{image_path}"
            )

            continue

        # ----------------------------------------------------
        # LOAD IMAGE
        # ----------------------------------------------------

        image = Image.open(
            image_path
        ).convert("RGB")

        # ----------------------------------------------------
        # PREPROCESS
        # ----------------------------------------------------

        image_tensor = transform(
            image
        )

        image_tensor = (
            image_tensor
            .unsqueeze(0)
            .to(DEVICE)
        )

        # ----------------------------------------------------
        # GET DINOv2 FEATURES
        # ----------------------------------------------------

        features = model.forward_features(
            image_tensor
        )

        # Patch tokens:
        # shape = [1, 256, 384]

        patches = features[
            "x_norm_patchtokens"
        ]

        patches = patches.squeeze(0)

        # Move to CPU
        patches = patches.cpu()

        # CLS token is also useful for reference
        cls_token = features[
            "x_norm_clstoken"
        ]

        cls_token = (
            cls_token
            .squeeze(0)
            .cpu()
        )

        patch_embeddings[
            image_id
        ] = {

            "patch_embeddings":
                patches,

            "cls_embedding":
                cls_token,

            "order_id":
                row["order_id"],

            "state":
                row["state"],

            "image_path":
                str(image_path)
        }


# ============================================================
# SAVE
# ============================================================

torch.save(
    patch_embeddings,
    OUTPUT_PATH
)


# ============================================================
# VALIDATION
# ============================================================

print("\n======================================")
print("PATCH EMBEDDING EXTRACTION COMPLETE")
print("======================================")

print(
    f"Expected images: {len(df)}"
)

print(
    f"Embeddings created: "
    f"{len(patch_embeddings)}"
)


if len(patch_embeddings) > 0:

    first_id = next(
        iter(patch_embeddings)
    )

    first_item = (
        patch_embeddings[first_id]
    )

    print(
        "\nExample image:",
        first_id
    )

    print(
        "Patch embedding shape:",
        first_item[
            "patch_embeddings"
        ].shape
    )

    print(
        "CLS embedding shape:",
        first_item[
            "cls_embedding"
        ].shape
    )


print("\nSaved to:")
print(OUTPUT_PATH)


# ============================================================
# GPU MEMORY
# ============================================================

if DEVICE.type == "cuda":

    allocated = (
        torch.cuda.memory_allocated()
        / (1024 ** 2)
    )

    reserved = (
        torch.cuda.memory_reserved()
        / (1024 ** 2)
    )

    print("\nGPU memory:")

    print(
        f"Allocated: "
        f"{allocated:.2f} MB"
    )

    print(
        f"Reserved:  "
        f"{reserved:.2f} MB"
    )