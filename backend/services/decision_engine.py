from decimal import Decimal
from typing import Any, Dict, Optional, Tuple
from backend.models.enums import ComplaintCategory, DecisionStatus, ComplaintStatus

def evaluate_complaint_decision(
    category: str,
    inference_result: Dict[str, Any],
    order_total: Decimal,
    affected_item_price: Optional[Decimal] = None,
    affected_item_quantity: int = 1,
    conf_low: float = 0.35,
    conf_high: float = 0.65
) -> Tuple[DecisionStatus, Decimal, str, float]:
    """
    Evaluates AI inference outputs against business decision rules.
    Returns: (decision_status, recommended_refund_amount, explanation, confidence_score)
    """
    if inference_result.get("status") != "SUCCESS":
        err = inference_result.get("error_message", "Inference execution failed.")
        explanation = f"Automated verification could not complete ({err}). Complaint escalated for human customer-care review."
        return DecisionStatus.MANUAL_REVIEW, Decimal("0.00"), explanation, 0.0

    confidence = float(inference_result.get("confidence", 0.0))

    # 1. Foreign Object / Insect Detection
    if category == ComplaintCategory.FOREIGN_OBJECT.value:
        is_contam = inference_result.get("is_contaminated", False)
        contam_conf = float(inference_result.get("contaminant_confidence", 0.0))
        safe_conf = float(inference_result.get("safe_confidence", 0.0))

        if is_contam:
            if contam_conf >= conf_high:
                explanation = (
                    f"Foreign contaminant detected in food photo with high confidence ({contam_conf:.1%}). "
                    f"Due to critical food safety standards, full order refund is recommended."
                )
                return DecisionStatus.APPROVED, order_total, explanation, contam_conf
            else:
                explanation = (
                    f"Possible contaminant flagged, but confidence ({contam_conf:.1%}) is below automatic threshold ({conf_high:.1%}). "
                    f"Escalated to human supervisor for manual visual inspection."
                )
                return DecisionStatus.ESCALATED, Decimal("0.00"), explanation, contam_conf
        else:
            if safe_conf >= conf_high:
                explanation = (
                    f"Visual inspection confirmed food appears clean and intact with {safe_conf:.1%} confidence. "
                    f"No foreign objects or insects identified in submitted photo."
                )
                return DecisionStatus.REJECTED, Decimal("0.00"), explanation, safe_conf
            else:
                explanation = (
                    f"Image analysis was inconclusive (confidence {confidence:.1%}). "
                    f"Sent to customer care specialist for review."
                )
                return DecisionStatus.MANUAL_REVIEW, Decimal("0.00"), explanation, confidence

    # 2. Spillage Detection
    elif category == ComplaintCategory.FOOD_SPILLAGE.value:
        spill_detected = inference_result.get("spill_detected", False)
        spill_conf = float(inference_result.get("spill_confidence", 0.0))
        neat_conf = float(inference_result.get("neat_confidence", 0.0))

        if spill_detected:
            # If affected item specified, refund that item, else refund full order
            refund_amt = (affected_item_price * affected_item_quantity) if (affected_item_price and affected_item_price > 0) else order_total
            if spill_conf >= conf_high:
                explanation = (
                    f"Food spillage or container leakage verified with {spill_conf:.1%} confidence. "
                    f"Refund of ₹{refund_amt:.2f} recommended."
                )
                return DecisionStatus.APPROVED, refund_amt, explanation, spill_conf
            else:
                explanation = (
                    f"Spillage detected with moderate confidence ({spill_conf:.1%}). "
                    f"A human reviewer will inspect the photo before refund authorization."
                )
                return DecisionStatus.MANUAL_REVIEW, Decimal("0.00"), explanation, spill_conf
        else:
            if neat_conf >= conf_high:
                explanation = (
                    f"Packaging and food containers detected in neat condition ({neat_conf:.1%} confidence). "
                    f"No visible spills or leaks detected."
                )
                return DecisionStatus.REJECTED, Decimal("0.00"), explanation, neat_conf
            else:
                explanation = "Container condition inconclusive. Route to manual customer service queue."
                return DecisionStatus.MANUAL_REVIEW, Decimal("0.00"), explanation, confidence

    # 3. Damaged / Tampered Packaging (DINOv2 Siamese Verifier)
    elif category == ComplaintCategory.DAMAGED_PACKAGING.value:
        tampering = inference_result.get("tampering_detected", False)
        same_prob = float(inference_result.get("same_probability", 0.5))
        threshold = float(inference_result.get("threshold", 0.38))
        margin = abs(same_prob - threshold)

        if tampering:
            if margin >= 0.15:
                explanation = (
                    f"Package integrity verification indicates substantial condition change from dispatch photo "
                    f"(P(unchanged) = {same_prob:.1%}, threshold = {threshold:.1%}). Tampering/damage verified."
                )
                return DecisionStatus.APPROVED, order_total, explanation, min(1.0, margin + 0.5)
            else:
                explanation = (
                    f"Package shows possible condition discrepancy near decision threshold "
                    f"(P(unchanged) = {same_prob:.1%}). Requires supervisor audit."
                )
                return DecisionStatus.ESCALATED, Decimal("0.00"), explanation, margin
        else:
            if margin >= 0.15:
                explanation = (
                    f"Package matches dispatch photograph condition (P(unchanged) = {same_prob:.1%}, "
                    f"threshold = {threshold:.1%}). No package tampering detected."
                )
                return DecisionStatus.REJECTED, Decimal("0.00"), explanation, min(1.0, margin + 0.5)
            else:
                explanation = "Package comparison is borderline. Forwarded for manual review."
                return DecisionStatus.MANUAL_REVIEW, Decimal("0.00"), explanation, margin

    # 4. Missing Food Item / Quantity Shortage / Incorrect Item
    else:
        verdict = inference_result.get("summary_verdict", "INCONCLUSIVE")
        missing_items = inference_result.get("missing_items", [])
        verified_items = inference_result.get("verified_items", [])
        unsupported = inference_result.get("unsupported_items", [])

        if unsupported:
            explanation = (
                f"Item '{', '.join(unsupported)}' contains ingredients not supported by automated visual detection. "
                f"Routed to manual customer-care review."
            )
            return DecisionStatus.MANUAL_REVIEW, Decimal("0.00"), explanation, 0.0

        if category in [ComplaintCategory.MISSING_FOOD_ITEM.value, ComplaintCategory.QUANTITY_SHORTAGE.value]:
            if missing_items:
                refund_amt = (affected_item_price * affected_item_quantity) if (affected_item_price and affected_item_price > 0) else order_total
                explanation = (
                    f"Visual verification confirmed absence of '{', '.join(missing_items)}'. "
                    f"Partial refund of ₹{refund_amt:.2f} recommended."
                )
                return DecisionStatus.APPROVED, refund_amt, explanation, max(confidence, 0.70)
            elif verified_items:
                explanation = (
                    f"Visual inspection detected expected item '{', '.join(verified_items)}' in submitted photograph. "
                    f"Complaint for missing item not substantiated."
                )
                return DecisionStatus.REJECTED, Decimal("0.00"), explanation, max(confidence, 0.70)
            else:
                explanation = "Items could not be clearly classified in submitted photo. Manual review required."
                return DecisionStatus.MANUAL_REVIEW, Decimal("0.00"), explanation, confidence

        else:  # INCORRECT_FOOD_ITEM
            if verdict == "DISCREPANCY_DETECTED":
                refund_amt = affected_item_price if affected_item_price else order_total
                explanation = "Food items in photo do not match expected order items. Complaint approved for refund."
                return DecisionStatus.APPROVED, refund_amt, explanation, max(confidence, 0.65)
            else:
                explanation = "Food contents require manual customer care verification."
                return DecisionStatus.MANUAL_REVIEW, Decimal("0.00"), explanation, confidence
