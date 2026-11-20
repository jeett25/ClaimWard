"""Runs the right model(s) for a complaint and reports what they found.

This is deliberately separate from the decision engine. The pipeline answers
"what does the evidence show"; the decision engine answers "what do we do about
it". Keeping them apart means a model can be swapped, or a second one chained
in, without touching anything that moves money.

Routing:

    missing / incorrect / shortage -> ingredients_detect  (+ package chain)
    spillage                       -> spillage_detect
    foreign object                 -> foreign_object_detect
    damaged packaging              -> siamese, two-stage chain

The chain on shortage matters. A short count in a photograph proves nothing --
the customer can simply photograph fewer items than they received. So a
shortfall never stands on its own: it triggers the package check, and only a
package that actually changed makes the shortage credible.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from PIL import Image
from sqlalchemy.orm import Session

from backend.ai_adapters.model_registry import ModelRegistry
from backend.models.entities import Order, OrderEvidence
from backend.models.enums import ComplaintCategory, EvidenceType
from backend.services import embedding_service, menu_service, settings_service
from backend.services.menu_service import LineExpectation

logger = logging.getLogger(__name__)

INGREDIENT_CATEGORIES = {
    ComplaintCategory.MISSING_FOOD_ITEM.value,
    ComplaintCategory.INCORRECT_FOOD_ITEM.value,
    ComplaintCategory.QUANTITY_SHORTAGE.value,
}


@dataclass
class ModelRun:
    """One model execution, persisted as a ModelInferenceResult row."""
    model_name: str
    model_version: str
    status: str
    duration_ms: float
    summary_verdict: str
    confidence: float
    similarity_score: Optional[float] = None
    raw: Dict[str, Any] = field(default_factory=dict)
    error_message: Optional[str] = None


@dataclass
class VerificationOutcome:
    category: str
    status: str                                   # SUCCESS | FAILED | SCENE_MISMATCH
    runs: List[ModelRun] = field(default_factory=list)
    primary: Dict[str, Any] = field(default_factory=dict)
    package: Optional[Dict[str, Any]] = None      # chained or direct package check
    lines: List[LineExpectation] = field(default_factory=list)
    findings: List[Dict[str, Any]] = field(default_factory=list)
    error_message: Optional[str] = None
    notes: List[str] = field(default_factory=list)

    @property
    def succeeded(self) -> bool:
        return self.status == "SUCCESS"


def _evidence(db: Session, order: Order, evidence_type: EvidenceType) -> Optional[OrderEvidence]:
    return (
        db.query(OrderEvidence)
        .filter(
            OrderEvidence.order_id == order.id,
            OrderEvidence.evidence_type == evidence_type.value,
        )
        .order_by(OrderEvidence.created_at.desc())
        .first()
    )


def _failed_run(adapter, message: str) -> ModelRun:
    """A record of a model that could not run.

    Without this a crashed model leaves no trace at all: the complaint shows a
    decision with nothing behind it, and an admin reviewing it cannot tell
    whether the model found nothing or never ran.
    """
    return ModelRun(
        model_name=getattr(adapter, "model_name", "unknown"),
        model_version=getattr(adapter, "model_version", "unknown"),
        status="FAILED",
        duration_ms=0.0,
        summary_verdict="INCONCLUSIVE",
        confidence=0.0,
        error_message=message[:1000],
    )


def _run_from(result: Dict[str, Any]) -> ModelRun:
    return ModelRun(
        model_name=result.get("model_name", "unknown"),
        model_version=result.get("model_version", "unknown"),
        status=result.get("status", "FAILED"),
        duration_ms=float(result.get("duration_ms", 0.0)),
        summary_verdict=result.get("summary_verdict", "INCONCLUSIVE"),
        confidence=float(result.get("confidence", 0.0)),
        similarity_score=result.get("similarity_score"),
        raw=result,
        error_message=result.get("error_message"),
    )


def run_package_chain(
    db: Session,
    order: Order,
    complaint_image: Image.Image,
    check_scene_consistency: bool = False,
) -> Dict[str, Any]:
    """Score dispatch -> delivery -> complaint and attribute any change."""
    registry = ModelRegistry.get_instance()
    adapter = registry.get_adapter_by_name("siamese")

    dispatch = _evidence(db, order, EvidenceType.RESTAURANT_DISPATCH)
    delivery = _evidence(db, order, EvidenceType.DELIVERY_COMPLETION)

    if dispatch is None:
        return {
            "model_name": adapter.model_name,
            "model_version": adapter.model_version,
            "status": "FAILED",
            "duration_ms": 0.0,
            "summary_verdict": "INCONCLUSIVE",
            "confidence": 0.0,
            "error_message": "No dispatch photograph is on record for this order.",
        }

    try:
        dispatch_features = embedding_service.features_for_evidence(dispatch)
        delivery_features = (
            embedding_service.features_for_evidence(delivery) if delivery else None
        )
        complaint_features = embedding_service.compute(complaint_image)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Package feature extraction failed")
        return {
            "model_name": adapter.model_name,
            "model_version": adapter.model_version,
            "status": "FAILED",
            "duration_ms": 0.0,
            "summary_verdict": "INCONCLUSIVE",
            "confidence": 0.0,
            "error_message": f"Could not read the package photographs: {exc}",
        }

    result = adapter.verify_chain(
        dispatch_features=dispatch_features,
        delivery_features=delivery_features,
        complaint_features=complaint_features,
    )

    # Scene-consistency floor. A genuine tamper produces a moderate drop in
    # similarity; a photograph of something else entirely produces a
    # catastrophic one. Only meaningful for package claims, where both photos
    # show the package -- for a spillage claim the customer photographs
    # unpacked food, which legitimately looks nothing like a sealed bag.
    if check_scene_consistency and result.get("status") == "SUCCESS":
        floor = settings_service.get_float(db, settings_service.SCENE_CONSISTENCY_FLOOR, 0.20)
        similarity = float(result.get("global_similarity", 1.0))
        if similarity < floor:
            result["scene_mismatch"] = True
            result["scene_similarity"] = similarity
            result["scene_floor"] = floor

    return result


def run_verification(
    db: Session,
    order: Order,
    category: str,
    complaint_image: Image.Image,
    claimed_classes: Optional[Sequence[str]] = None,
) -> VerificationOutcome:
    """Execute the checks this complaint needs and collect what they found.

    The package chain runs **first, on every complaint**, whatever the customer
    reported. Tampering is not a thing a customer has to think to claim: it is
    a property of the delivery, and it is the only evidence that can say *where*
    in the chain something went wrong. A spill is a spill either way -- but a
    spill in a package that was opened in transit is the courier's doing, and
    the same spill in a package that arrived sealed is the kitchen's.

    The category model then runs second and says *what* went wrong.
    """
    outcome = VerificationOutcome(category=category, status="SUCCESS")
    registry = ModelRegistry.get_instance()

    is_package_claim = category == ComplaintCategory.DAMAGED_PACKAGING.value

    # ---------------- 1. The package chain, always ----------------
    package = run_package_chain(
        db, order, complaint_image, check_scene_consistency=is_package_claim
    )
    outcome.package = package
    outcome.runs.append(_run_from(package))

    if is_package_claim:
        outcome.primary = package
        if package.get("status") != "SUCCESS":
            outcome.status = "FAILED"
            outcome.error_message = package.get("error_message")
        elif package.get("scene_mismatch"):
            outcome.status = "SCENE_MISMATCH"
            outcome.notes.append(
                "The photograph does not appear to show the same package that was "
                "delivered."
            )
        return outcome

    if package.get("status") == "SUCCESS":
        outcome.notes.append(package.get("attribution_note", ""))
    else:
        # Not fatal: the package simply cannot be used to attribute fault here.
        outcome.notes.append(
            f"The package could not be compared: {package.get('error_message')}"
        )

    # ---------------- 2. The category model ----------------
    try:
        adapter = registry.get_adapter_for_category(category)
    except Exception as exc:  # noqa: BLE001
        outcome.status = "FAILED"
        outcome.error_message = f"No model is configured for this complaint type: {exc}"
        return outcome

    if category in (
        ComplaintCategory.FOOD_SPILLAGE.value,
        ComplaintCategory.FOREIGN_OBJECT.value,
    ):
        try:
            result = adapter.verify(image=complaint_image)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Detector failed for %s", category)
            outcome.status = "FAILED"
            outcome.error_message = f"Image analysis failed: {exc}"
            outcome.runs.append(_failed_run(adapter, str(exc)))
            return outcome

        outcome.runs.append(_run_from(result))
        outcome.primary = result
        if result.get("status") != "SUCCESS":
            outcome.status = "FAILED"
            outcome.error_message = result.get("error_message")
        return outcome

    # ---------------- Order contents ----------------
    outcome.lines = menu_service.build_order_expectation(order.items)

    try:
        result = adapter.verify(
            image=complaint_image,
            lines=outcome.lines,
            claimed_classes=claimed_classes,
            db=db,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Ingredient verification failed")
        outcome.status = "FAILED"
        outcome.error_message = f"Image analysis failed: {exc}"
        outcome.runs.append(_failed_run(adapter, str(exc)))
        return outcome

    outcome.runs.append(_run_from(result))
    outcome.primary = result
    outcome.findings = result.get("findings", [])

    return outcome
