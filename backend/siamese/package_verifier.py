"""DINOv2 package verifier: is the customer's package in the same condition as
the restaurant's reference photo?

This module is the single source of truth for the model, the preprocessing and
the scoring. The pipeline scripts (step3..step5) and the frontend all import it,
so the features the verifier was fitted on are computed exactly the way the app
computes them. (They used to be copied into five files, where any edit to one
copy silently invalidated the fitted threshold.)

How a pair is scored:

  1. Both photos go through DINOv2 at IMAGE_SIZE px on the longer side, aspect
     ratio kept, no centre crop -- damage at the edges of a package stays in
     view, and small dents keep enough pixels to register.
  2. Three similarities are computed:
       global_similarity  cosine of the two CLS embeddings (overall look)
       patch_similarity   every patch matched to its best counterpart in the
                          other photo, averaged (robust to angle changes)
       patch_worst        the same matches, but only the worst WORST_FRACTION
                          of them -- a torn corner covering 5% of the photo
                          barely moves an average, but dominates this
  3. A logistic regression fitted by step5_fit.py turns the three into the
     probability that the condition is unchanged, and compares it with the
     threshold chosen there.

    python backend/siamese/package_verifier.py reference.jpg customer.jpg
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import torch
import torch.nn.functional as F
from PIL import Image, ImageOps
from torchvision.transforms import InterpolationMode
from torchvision.transforms import functional as TF

# ============================================================
# PATHS -- all derived from this file, so the repo works anywhere
# ============================================================

SIAMESE_DIR = Path(__file__).resolve().parent
ROOT_DIR = SIAMESE_DIR.parents[1]

DATA_DIR = SIAMESE_DIR / "data"                         # committed results + config
ORDERS_DIR = ROOT_DIR / "data" / "siamese" / "orders"   # package photos (not in git)

METADATA_PATH = DATA_DIR / "image_metadata.csv"
PAIRS_PATH = DATA_DIR / "pairs.csv"
FEATURES_PATH = DATA_DIR / "dinov2_features.pt"         # cache, gitignored
SCORES_PATH = DATA_DIR / "pair_scores.csv"
CV_PREDICTIONS_PATH = DATA_DIR / "cv_predictions.csv"
CV_RESULTS_PATH = DATA_DIR / "cv_results.csv"
CONFIG_PATH = DATA_DIR / "hybrid_config.json"

# ============================================================
# MODEL + FEATURE SETTINGS
#
# Changing any of these invalidates the fitted config: re-run step3..step5.
# The config records them, and verify_package refuses a config that disagrees.
# ============================================================

# ViT-B/14 with registers: the register tokens soak up the high-norm artefact
# patches plain DINOv2 produces, which gives cleaner patch features -- the part
# the damage signal relies on. "dinov2_vitb14" also works if this is unavailable.
MODEL_NAME = "dinov2_vitb14_reg"
IMAGE_SIZE = 448          # longer side in px; rounded down to a multiple of PATCH
PATCH = 14
WORST_FRACTION = 0.10     # share of patches that count as "worst-matching"
FEATURE_NAMES = ["global_similarity", "patch_similarity", "patch_worst"]
CONFIG_VERSION = 2

IMAGENET_MEAN = [0.485, 0.456, 0.406]
IMAGENET_STD = [0.229, 0.224, 0.225]

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")


# ============================================================
# LOADING
# ============================================================

def load_config(path: Path = CONFIG_PATH) -> dict:
    if not path.exists():
        raise FileNotFoundError(
            f"Config file not found: {path}\n"
            f"Fit the verifier: python backend/siamese/step5_fit.py"
        )
    with open(path, "r", encoding="utf-8") as f:
        config = json.load(f)
    check_config(config)
    return config


def check_config(config: dict) -> None:
    """Refuse a config fitted on different features than this code computes."""
    if config.get("version") != CONFIG_VERSION:
        raise RuntimeError(
            "hybrid_config.json was written by the old verifier (ViT-S, 224 px, "
            "two features) and does not fit the current scoring.\n"
            "Refit it: run backend/siamese/step1_metadata.py through step5_fit.py "
            "(see docs/RETRAIN.md, Part 2)."
        )
    expected = {"model": MODEL_NAME, "image_size": IMAGE_SIZE,
                "worst_fraction": WORST_FRACTION, "features": FEATURE_NAMES}
    wrong = {k: (config.get(k), v) for k, v in expected.items() if config.get(k) != v}
    if wrong:
        detail = ", ".join(f"{k}: config has {a!r}, code uses {b!r}"
                           for k, (a, b) in wrong.items())
        raise RuntimeError(
            f"hybrid_config.json does not match package_verifier.py ({detail}).\n"
            f"Re-run step3_features.py, step4_scores.py and step5_fit.py."
        )


def load_model():
    print(f"Using device: {DEVICE}")
    if DEVICE.type == "cuda":
        print("GPU:", torch.cuda.get_device_name(0))
    print(f"Loading {MODEL_NAME}...")
    # Downloads the weights from GitHub the first time; cached afterwards.
    model = torch.hub.load(
        "facebookresearch/dinov2",
        MODEL_NAME,
        trust_repo=True,
        skip_validation=True,
    )
    model = model.to(DEVICE)
    model.eval()
    print("DINOv2 loaded.")
    return model


# ============================================================
# PREPROCESSING
# ============================================================

def load_image(image_input) -> Image.Image:
    """Open a path, an uploaded file or a PIL image, upright and in RGB.

    Phone photos are usually stored sideways with an EXIF flag saying how to
    rotate them. PIL ignores that flag, so without exif_transpose a reference
    and a customer photo of the same package can reach the model at 90 degrees
    to each other.
    """
    if isinstance(image_input, Image.Image):
        image = image_input
    else:
        # A str/Path, or a file-like object such as Streamlit's UploadedFile.
        image = Image.open(image_input)
    return ImageOps.exif_transpose(image).convert("RGB")


def preprocess(image: Image.Image) -> torch.Tensor:
    """Resize the longer side to IMAGE_SIZE, keep aspect ratio, no crop."""
    w, h = image.size
    scale = IMAGE_SIZE / max(w, h)
    new_w = max(PATCH, int(w * scale) // PATCH * PATCH)
    new_h = max(PATCH, int(h * scale) // PATCH * PATCH)
    image = TF.resize(image, [new_h, new_w],
                      interpolation=InterpolationMode.BICUBIC, antialias=True)
    tensor = TF.normalize(TF.to_tensor(image), IMAGENET_MEAN, IMAGENET_STD)
    return tensor.unsqueeze(0)


# ============================================================
# FEATURES
# ============================================================

def extract_features(model, image_input):
    """CLS embedding [D] and patch embeddings [N, D], on the CPU."""
    tensor = preprocess(load_image(image_input)).to(DEVICE)
    with torch.no_grad():
        features = model.forward_features(tensor)
    cls_embedding = features["x_norm_clstoken"][0].float().cpu()
    patch_embeddings = features["x_norm_patchtokens"][0].float().cpu()
    return cls_embedding, patch_embeddings


def pair_features(cls_a, patches_a, cls_b, patches_b) -> dict:
    """The three similarities for one pair. Symmetric in a and b."""
    global_similarity = F.cosine_similarity(
        cls_a.float().unsqueeze(0), cls_b.float().unsqueeze(0)).item()

    a = F.normalize(patches_a.float(), p=2, dim=1)
    b = F.normalize(patches_b.float(), p=2, dim=1)
    similarity_matrix = a @ b.T                      # [Na, Nb]

    # Best counterpart of every patch, in both directions: A->B catches parts
    # of the reference that are gone, B->A catches new things (a tear, a stain).
    best_a_to_b = similarity_matrix.max(dim=1).values
    best_b_to_a = similarity_matrix.max(dim=0).values

    patch_similarity = (best_a_to_b.mean() + best_b_to_a.mean()).item() / 2

    def worst_mean(best):
        k = max(1, int(round(WORST_FRACTION * best.numel())))
        return best.topk(k, largest=False).values.mean()

    patch_worst = (worst_mean(best_a_to_b) + worst_mean(best_b_to_a)).item() / 2

    return {
        "global_similarity": global_similarity,
        "patch_similarity": patch_similarity,
        "patch_worst": patch_worst,
    }


# ============================================================
# SCORING
# ============================================================

def same_probability(features: dict, config: dict) -> tuple[float, dict]:
    """Probability the condition is unchanged, plus each feature's pull on it.

    The contributions are in log-odds: positive pushes toward "same condition",
    negative toward "changed".
    """
    logit = config["intercept"]
    contributions = {}
    for name, mean, std, coef in zip(config["features"], config["feature_mean"],
                                     config["feature_std"], config["coef"]):
        z = (features[name] - mean) / (std or 1.0)
        contributions[name] = coef * z
        logit += coef * z
    return 1.0 / (1.0 + math.exp(-logit)), contributions


def verify_package(model, reference_image, customer_image, config=None) -> dict:
    if config is None:
        config = load_config()
    else:
        check_config(config)

    ref_cls, ref_patches = extract_features(model, reference_image)
    cust_cls, cust_patches = extract_features(model, customer_image)

    features = pair_features(ref_cls, ref_patches, cust_cls, cust_patches)
    probability, contributions = same_probability(features, config)
    threshold = config["threshold"]

    # probability >= threshold -> same condition
    # probability <  threshold -> changed
    predicted_label = int(probability >= threshold)
    tampering_detected = predicted_label == 0

    return {
        **features,
        "same_probability": float(probability),
        "threshold": float(threshold),
        "decision_margin": float(probability - threshold),
        "contributions": contributions,
        "predicted_label": predicted_label,
        "decision": "CONDITION CHANGED" if tampering_detected else "SAME CONDITION",
        "tampering_detected": tampering_detected,
    }


# ============================================================
# COMMAND-LINE CHECK
# ============================================================

if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Compare a reference and a customer photo.")
    ap.add_argument("reference", type=Path)
    ap.add_argument("customer", type=Path)
    args = ap.parse_args()

    cfg = load_config()
    result = verify_package(load_model(), args.reference, args.customer, cfg)

    print(f"\n{result['decision']}")
    print(f"  P(same condition) = {result['same_probability']:.3f}  "
          f"(threshold {result['threshold']:.3f})")
    for name in FEATURE_NAMES:
        print(f"  {name:18s} {result[name]:.4f}  "
              f"(pull {result['contributions'][name]:+.2f})")
