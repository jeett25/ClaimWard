"""Package condition verification (DINOv2).

This adapter used to reimplement the scoring: preprocessing, the three
similarities and the logistic regression were copied out of
`backend/siamese/package_verifier.py`. That is exactly the failure the siamese
README warns about -- the fitted threshold in hybrid_config.json is only valid
for the pipeline it was fitted on, and a second copy that drifts by a resize or
a normalisation silently invalidates every decision while still returning
plausible numbers.

It now imports that module and uses it, so there is one implementation.

What changed functionally: the chain is compared in **two** passes rather than
one, which is what makes fault attribution possible.

    dispatch --[A]-- delivery --[B]-- complaint

    A changed                -> tampered in transit  -> courier at fault
    A same, B changed        -> changed after handover -> claim rejected
    A same, B same           -> nothing happened     -> claim rejected

Comparing only dispatch against the complaint photo (the previous behaviour)
can tell you *that* something changed but never *where*, so it can never
exonerate or implicate the delivery partner.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import torch
from PIL import Image

from backend.ai_adapters.base_adapter import BaseAIAdapter

ROOT_DIR = Path(__file__).resolve().parents[2]
SIAMESE_DIR = ROOT_DIR / "backend" / "siamese"


def _verifier():
    if str(SIAMESE_DIR) not in sys.path:
        sys.path.insert(0, str(SIAMESE_DIR))
    import package_verifier  # noqa: E402
    return package_verifier


class PackageAdapter(BaseAIAdapter):
    def __init__(self):
        self._model = None
        self._config = None

    @property
    def model_name(self) -> str:
        return "siamese_dinov2"

    @property
    def model_version(self) -> str:
        verifier = _verifier()
        return f"{verifier.MODEL_NAME}_hybrid"

    def load(self) -> None:
        verifier = _verifier()
        if self._config is None:
            # Raises if the config was fitted on a different backbone, image
            # size or feature set than this code computes.
            self._config = verifier.load_config()
        if self._model is None:
            from backend.services import embedding_service
            self._model = embedding_service.get_model()

    # ------------------------------------------------------------------
    # Single comparison
    # ------------------------------------------------------------------

    def compare_features(
        self,
        reference: Tuple[torch.Tensor, torch.Tensor],
        candidate: Tuple[torch.Tensor, torch.Tensor],
    ) -> Dict[str, Any]:
        """Score one pair from already-extracted features."""
        self.load()
        verifier = _verifier()

        features = verifier.pair_features(
            reference[0], reference[1], candidate[0], candidate[1]
        )
        probability, contributions = verifier.same_probability(features, self._config)
        threshold = float(self._config["threshold"])
        changed = probability < threshold

        return {
            **features,
            "same_probability": float(probability),
            "threshold": threshold,
            "decision_margin": float(probability - threshold),
            "contributions": contributions,
            "changed": changed,
            "decision": "CONDITION CHANGED" if changed else "SAME CONDITION",
        }

    def verify(
        self,
        reference_image: Image.Image,
        complaint_image: Image.Image,
        intermediate_image: Optional[Image.Image] = None,
    ) -> Dict[str, Any]:
        """Single comparison from two images. Kept for direct/testing use."""
        self.load()
        from backend.services import embedding_service

        start = time.time()
        ref = embedding_service.compute(reference_image)
        comp = embedding_service.compute(complaint_image)
        result = self.compare_features(ref, comp)
        duration_ms = (time.time() - start) * 1000

        return {
            "model_name": self.model_name,
            "model_version": self.model_version,
            "status": "SUCCESS",
            "duration_ms": duration_ms,
            "summary_verdict": result["decision"],
            "tampering_detected": result["changed"],
            "same_probability": result["same_probability"],
            "threshold": result["threshold"],
            "confidence": min(1.0, abs(result["decision_margin"]) + 0.5),
            "similarity_score": result["global_similarity"],
            "global_similarity": result["global_similarity"],
            "patch_similarity": result["patch_similarity"],
            "patch_worst": result["patch_worst"],
        }

    # ------------------------------------------------------------------
    # Two-stage chain
    # ------------------------------------------------------------------

    def verify_chain(
        self,
        dispatch_features: Optional[Tuple[torch.Tensor, torch.Tensor]],
        delivery_features: Optional[Tuple[torch.Tensor, torch.Tensor]],
        complaint_features: Tuple[torch.Tensor, torch.Tensor],
    ) -> Dict[str, Any]:
        """Compare the whole evidence chain and attribute the change to a stage.

        Degrades honestly: if the delivery photograph is missing, only
        dispatch-vs-complaint can be scored, and the result says the stage
        could not be attributed rather than guessing.
        """
        self.load()
        start = time.time()

        stage_a: Optional[Dict[str, Any]] = None
        stage_b: Optional[Dict[str, Any]] = None

        if dispatch_features is not None and delivery_features is not None:
            stage_a = self.compare_features(dispatch_features, delivery_features)
        if delivery_features is not None:
            stage_b = self.compare_features(delivery_features, complaint_features)

        fallback: Optional[Dict[str, Any]] = None
        if stage_a is None and stage_b is None:
            if dispatch_features is None:
                return {
                    "model_name": self.model_name,
                    "model_version": self.model_version,
                    "status": "FAILED",
                    "duration_ms": (time.time() - start) * 1000,
                    "error_message": "No dispatch photograph is available to compare against.",
                }
            fallback = self.compare_features(dispatch_features, complaint_features)

        duration_ms = (time.time() - start) * 1000

        if fallback is not None:
            # Only one usable pair: we can say whether the package changed, but
            # not where in the chain it happened.
            return self._result(
                duration_ms=duration_ms,
                tampering=fallback["changed"],
                attribution="UNATTRIBUTED",
                primary=fallback,
                stage_a=None,
                stage_b=stage_b,
                note=(
                    "The delivery photograph is missing, so the change could not "
                    "be placed before or after handover."
                ),
            )

        changed_in_transit = bool(stage_a and stage_a["changed"])
        changed_after = bool(stage_b and stage_b["changed"])

        if changed_in_transit:
            attribution = "IN_TRANSIT"
            tampering = True
            primary = stage_a
            note = "The package changed between leaving the restaurant and reaching the door."
        elif changed_after:
            attribution = "AFTER_HANDOVER"
            tampering = False
            primary = stage_b
            note = "The package matched at the door and changed afterwards."
        else:
            attribution = "NONE"
            tampering = False
            primary = stage_b or stage_a
            note = "The package matched at every stage of the chain."

        return self._result(
            duration_ms=duration_ms,
            tampering=tampering,
            attribution=attribution,
            primary=primary,
            stage_a=stage_a,
            stage_b=stage_b,
            note=note,
        )

    def _result(
        self,
        duration_ms: float,
        tampering: bool,
        attribution: str,
        primary: Dict[str, Any],
        stage_a: Optional[Dict[str, Any]],
        stage_b: Optional[Dict[str, Any]],
        note: str,
    ) -> Dict[str, Any]:
        def summarise(stage: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
            if stage is None:
                return None
            return {
                "same_probability": stage["same_probability"],
                "threshold": stage["threshold"],
                "decision_margin": stage["decision_margin"],
                "changed": stage["changed"],
                "global_similarity": stage["global_similarity"],
                "patch_similarity": stage["patch_similarity"],
                "patch_worst": stage["patch_worst"],
            }

        return {
            "model_name": self.model_name,
            "model_version": self.model_version,
            "status": "SUCCESS",
            "duration_ms": duration_ms,
            "summary_verdict": (
                "TAMPERED IN TRANSIT" if attribution == "IN_TRANSIT"
                else "CHANGED AFTER HANDOVER" if attribution == "AFTER_HANDOVER"
                else "CONDITION CHANGED" if tampering
                else "SAME CONDITION"
            ),
            "tampering_detected": tampering,
            "attribution": attribution,
            "attribution_note": note,
            "same_probability": primary["same_probability"],
            "threshold": primary["threshold"],
            "confidence": min(1.0, abs(primary["decision_margin"]) + 0.5),
            "similarity_score": primary["global_similarity"],
            "global_similarity": primary["global_similarity"],
            "patch_similarity": primary["patch_similarity"],
            "patch_worst": primary["patch_worst"],
            "stage_dispatch_to_delivery": summarise(stage_a),
            "stage_delivery_to_complaint": summarise(stage_b),
        }
