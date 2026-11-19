import json
import math
import time
from pathlib import Path
from typing import Any, Dict, Optional
import torch
import torch.nn.functional as F
from PIL import Image, ImageOps
from torchvision.transforms import InterpolationMode
from torchvision.transforms import functional as TF

from backend.ai_adapters.base_adapter import BaseAIAdapter

ROOT_DIR = Path(__file__).resolve().parents[2]
SIAMESE_DIR = ROOT_DIR / "backend" / "siamese"
CONFIG_PATH = SIAMESE_DIR / "data" / "hybrid_config.json"

IMAGENET_MEAN = [0.485, 0.456, 0.406]
IMAGENET_STD = [0.229, 0.224, 0.225]
DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")

class PackageAdapter(BaseAIAdapter):
    def __init__(self):
        self._model = None
        self._config = None
        self._model_name = "dinov2_vits14"

    @property
    def model_name(self) -> str:
        return "siamese_dinov2"

    @property
    def model_version(self) -> str:
        return f"{self._model_name}_hybrid"

    def load(self) -> None:
        if self._config is None:
            if not CONFIG_PATH.exists():
                raise FileNotFoundError(f"Package verification config missing at {CONFIG_PATH}")
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                self._config = json.load(f)
            self._model_name = self._config.get("model", "dinov2_vits14")

        if self._model is None:
            # Load DINOv2 from torch hub
            self._model = torch.hub.load(
                "facebookresearch/dinov2",
                self._model_name,
                trust_repo=True,
                skip_validation=True
            )
            self._model = self._model.to(DEVICE)
            self._model.eval()

    def _preprocess(self, image: Image.Image, image_size: int = 448, patch: int = 14) -> torch.Tensor:
        image = ImageOps.exif_transpose(image).convert("RGB")
        w, h = image.size
        scale = image_size / max(w, h)
        new_w = max(patch, int(w * scale) // patch * patch)
        new_h = max(patch, int(h * scale) // patch * patch)
        resized = TF.resize(image, [new_h, new_w], interpolation=InterpolationMode.BICUBIC, antialias=True)
        tensor = TF.normalize(TF.to_tensor(resized), IMAGENET_MEAN, IMAGENET_STD)
        return tensor.unsqueeze(0).to(DEVICE)

    def _extract_features(self, image: Image.Image, image_size: int = 448):
        tensor = self._preprocess(image, image_size=image_size)
        with torch.no_grad():
            features = self._model.forward_features(tensor)
        cls_emb = features["x_norm_clstoken"][0].float().cpu()
        patch_emb = features["x_norm_patchtokens"][0].float().cpu()
        return cls_emb, patch_emb

    def verify(
        self,
        reference_image: Image.Image,
        complaint_image: Image.Image,
        intermediate_image: Optional[Image.Image] = None
    ) -> Dict[str, Any]:
        self.load()
        start_time = time.time()

        image_size = self._config.get("image_size", 448 if self._config.get("version") == 2 else 224)

        ref_cls, ref_patches = self._extract_features(reference_image, image_size)
        comp_cls, comp_patches = self._extract_features(complaint_image, image_size)

        # Global cosine similarity
        global_sim = F.cosine_similarity(ref_cls.unsqueeze(0), comp_cls.unsqueeze(0)).item()

        # Bidirectional patch similarity
        a = F.normalize(ref_patches, p=2, dim=1)
        b = F.normalize(comp_patches, p=2, dim=1)
        sim_mat = a @ b.T
        best_a_to_b = sim_mat.max(dim=1).values
        best_b_to_a = sim_mat.max(dim=0).values
        patch_sim = (best_a_to_b.mean() + best_b_to_a.mean()).item() / 2.0

        # Check config version
        threshold = float(self._config.get("threshold", 0.3802))

        if self._config.get("version") == 2:
            # Version 2 (3 features with logistic regression)
            worst_fraction = self._config.get("worst_fraction", 0.10)
            k_a = max(1, int(round(worst_fraction * best_a_to_b.numel())))
            k_b = max(1, int(round(worst_fraction * best_b_to_a.numel())))
            worst_a = best_a_to_b.topk(k_a, largest=False).values.mean()
            worst_b = best_b_to_a.topk(k_b, largest=False).values.mean()
            patch_worst = (worst_a + worst_b).item() / 2.0

            features = {
                "global_similarity": global_sim,
                "patch_similarity": patch_sim,
                "patch_worst": patch_worst
            }
            logit = self._config["intercept"]
            for name, mean, std, coef in zip(
                self._config["features"], self._config["feature_mean"],
                self._config["feature_std"], self._config["coef"]
            ):
                z = (features[name] - mean) / (std or 1.0)
                logit += coef * z
            same_prob = 1.0 / (1.0 + math.exp(-logit))
            score = same_prob
            tampering_detected = same_prob < threshold
        else:
            # Version 1 (2 features linear combination)
            g_mean = self._config.get("global_mean", 0.5349)
            g_std = self._config.get("global_std", 0.1286)
            p_mean = self._config.get("patch_mean", 0.5816)
            p_std = self._config.get("patch_std", 0.0898)
            alpha_g = self._config.get("alpha_global", 0.65)
            alpha_p = self._config.get("alpha_patch", 0.35)

            z_g = (global_sim - g_mean) / (g_std or 1.0)
            z_p = (patch_sim - p_mean) / (p_std or 1.0)
            raw_score = alpha_g * z_g + alpha_p * z_p
            # Sigmoid mapping to probability [0, 1]
            same_prob = 1.0 / (1.0 + math.exp(-raw_score))
            score = same_prob
            # In v1 threshold: if same_prob < threshold -> condition changed
            tampering_detected = same_prob < threshold

        duration_ms = (time.time() - start_time) * 1000
        verdict = "CONDITION CHANGED" if tampering_detected else "SAME CONDITION"

        return {
            "model_name": self.model_name,
            "model_version": self.model_version,
            "status": "SUCCESS",
            "duration_ms": duration_ms,
            "summary_verdict": verdict,
            "tampering_detected": tampering_detected,
            "same_probability": same_prob,
            "threshold": threshold,
            "confidence": abs(same_prob - threshold) + 0.5,
            "similarity_score": global_sim,
            "global_similarity": global_sim,
            "patch_similarity": patch_sim
        }
