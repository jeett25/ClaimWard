from pathlib import Path
import json

import numpy as np
import torch
import torch.nn.functional as F

from PIL import Image
from torchvision import transforms


# ============================================================
# CONFIG
# ============================================================

CONFIG_PATH = Path(__file__).resolve().parent / "data" / "hybrid_config.json"

DEVICE = torch.device(
    "cuda"
    if torch.cuda.is_available()
    else "cpu"
)


# ============================================================
# IMAGE PREPROCESSING
# ============================================================

transform = transforms.Compose(
    [
        transforms.Resize(256),
        transforms.CenterCrop(224),
        transforms.ToTensor(),

        transforms.Normalize(
            mean=[
                0.485,
                0.456,
                0.406,
            ],
            std=[
                0.229,
                0.224,
                0.225,
            ],
        ),
    ]
)


# ============================================================
# LOAD CONFIG
# ============================================================

def load_config():

    if not CONFIG_PATH.exists():

        raise FileNotFoundError(
            f"Config file not found: "
            f"{CONFIG_PATH}"
        )

    with open(
        CONFIG_PATH,
        "r",
        encoding="utf-8",
    ) as f:

        config = json.load(f)

    return config


# ============================================================
# LOAD DINOv2
# ============================================================

def load_model():

    print(
        f"Using device: {DEVICE}"
    )

    if torch.cuda.is_available():

        print(
            "GPU:",
            torch.cuda.get_device_name(0)
        )

    print(
        "Loading DINOv2 ViT-S/14..."
    )

    model = torch.hub.load(
        "facebookresearch/dinov2",
        "dinov2_vits14",
        trust_repo=True,
        skip_validation=True,
    )

    model = model.to(
        DEVICE
    )

    model.eval()

    print(
        "DINOv2 loaded."
    )

    return model


# ============================================================
# OPEN IMAGE
# ============================================================

def prepare_image(
    image_input
):
    """
    image_input can be:

    - path string
    - Path
    - PIL Image
    """

    if isinstance(
        image_input,
        (str, Path)
    ):

        image = Image.open(
            image_input
        ).convert(
            "RGB"
        )

    elif isinstance(
        image_input,
        Image.Image
    ):

        image = image_input.convert(
            "RGB"
        )

    else:

        raise TypeError(
            "Input must be a file path "
            "or PIL Image."
        )


    tensor = transform(
        image
    )

    tensor = tensor.unsqueeze(
        0
    )

    tensor = tensor.to(
        DEVICE
    )

    return tensor


# ============================================================
# EXTRACT FEATURES
# ============================================================

def extract_features(
    model,
    image_input
):

    tensor = prepare_image(
        image_input
    )


    with torch.no_grad():

        features = (
            model.forward_features(
                tensor
            )
        )


    cls_embedding = (
        features[
            "x_norm_clstoken"
        ][0]
    )


    patch_embeddings = (
        features[
            "x_norm_patchtokens"
        ][0]
    )


    return (
        cls_embedding,
        patch_embeddings
    )


# ============================================================
# GLOBAL SIMILARITY
# ============================================================

def calculate_global_similarity(
    cls_a,
    cls_b
):

    score = F.cosine_similarity(
        cls_a.unsqueeze(0),
        cls_b.unsqueeze(0),
    )

    return float(
        score.item()
    )


# ============================================================
# PATCH SIMILARITY
# ============================================================

def calculate_patch_similarity(
    patches_a,
    patches_b
):

    # Normalize every patch vector
    patches_a = F.normalize(
        patches_a,
        p=2,
        dim=1
    )

    patches_b = F.normalize(
        patches_b,
        p=2,
        dim=1
    )


    # 256 x 256 similarity matrix
    similarity_matrix = (

        patches_a
        @
        patches_b.T

    )


    # Each patch from image A
    # finds its best patch in B
    a_to_b = (

        similarity_matrix
        .max(
            dim=1
        )
        .values
        .mean()

    )


    # Each patch from image B
    # finds its best patch in A
    b_to_a = (

        similarity_matrix
        .max(
            dim=0
        )
        .values
        .mean()

    )


    symmetric_score = (

        a_to_b
        +
        b_to_a

    ) / 2.0


    return float(
        symmetric_score.item()
    )


# ============================================================
# SCORE STANDARDIZATION
# ============================================================

def standardize_score(
    value,
    mean,
    std
):

    if std == 0:

        std = 1.0


    return (

        value - mean

    ) / std


# ============================================================
# VERIFY PACKAGE
# ============================================================

def verify_package(
    model,
    reference_image,
    customer_image,
    config=None
):

    if config is None:

        config = load_config()


    # ========================================================
    # EXTRACT FEATURES
    # ========================================================

    (
        ref_cls,
        ref_patches

    ) = extract_features(

        model,
        reference_image

    )


    (
        customer_cls,
        customer_patches

    ) = extract_features(

        model,
        customer_image

    )


    # ========================================================
    # RAW SIMILARITIES
    # ========================================================

    global_similarity = (
        calculate_global_similarity(
            ref_cls,
            customer_cls
        )
    )


    patch_similarity = (
        calculate_patch_similarity(
            ref_patches,
            customer_patches
        )
    )


    # ========================================================
    # STANDARDIZE
    # ========================================================

    global_z = standardize_score(

        global_similarity,

        config[
            "global_mean"
        ],

        config[
            "global_std"
        ],

    )


    patch_z = standardize_score(

        patch_similarity,

        config[
            "patch_mean"
        ],

        config[
            "patch_std"
        ],

    )


    # ========================================================
    # HYBRID SCORE
    # ========================================================

    hybrid_score = (

        config[
            "alpha_global"
        ]
        * global_z

        +

        config[
            "alpha_patch"
        ]
        * patch_z

    )


    threshold = (
        config[
            "threshold"
        ]
    )


    # ========================================================
    # DECISION
    #
    # score >= threshold
    #       -> same
    #
    # score < threshold
    #       -> changed
    # ========================================================

    predicted_label = int(

        hybrid_score
        >=
        threshold

    )


    if predicted_label == 1:

        decision = (
            "SAME CONDITION"
        )

        tampering_detected = False

    else:

        decision = (
            "CONDITION CHANGED"
        )

        tampering_detected = True


    # ========================================================
    # DISTANCE FROM DECISION BOUNDARY
    # ========================================================

    decision_margin = (

        hybrid_score
        -
        threshold

    )


    # ========================================================
    # RESULT
    # ========================================================

    result = {

        "global_similarity":
            float(
                global_similarity
            ),

        "patch_similarity":
            float(
                patch_similarity
            ),

        "global_z":
            float(
                global_z
            ),

        "patch_z":
            float(
                patch_z
            ),

        "hybrid_score":
            float(
                hybrid_score
            ),

        "threshold":
            float(
                threshold
            ),

        "decision_margin":
            float(
                decision_margin
            ),

        "predicted_label":
            predicted_label,

        "decision":
            decision,

        "tampering_detected":
            tampering_detected,

        "global_weight":
            float(
                config[
                    "alpha_global"
                ]
            ),

        "patch_weight":
            float(
                config[
                    "alpha_patch"
                ]
            ),
    }


    return result


# ============================================================
# OPTIONAL COMMAND-LINE TEST
# ============================================================

if __name__ == "__main__":

    model = load_model()

    config = load_config()

    print(
        "\nPackage verifier ready."
    )

    print(
        "\nDeployment configuration:"
    )

    print(
        f"Global weight: "
        f"{config['alpha_global']:.2f}"
    )

    print(
        f"Patch weight: "
        f"{config['alpha_patch']:.2f}"
    )

    print(
        f"Threshold: "
        f"{config['threshold']:.4f}"
    )