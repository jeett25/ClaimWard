"""Why a complaint was decided the way it was.

One builder, used by both the admin console and the customer's own verdict, so
the explanation a reviewer sees and the explanation the customer sees can never
drift apart.

Two layers, matching the design:

* **Reasoning in plain words** is always included. "Rejected because the
  package in your photo matches the one photographed at your door" is a reason;
  "rejected" is an assertion.
* **Visual evidence** -- the annotated detections, the three-photo chain, the
  per-stage package scores -- is included only when asked for. It is on during
  a demonstration, where showing the boxes is the point, and off in production,
  where handing a customer the model's internals invites gaming.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.models.entities import Complaint
from backend.models.enums import EvidenceType
from backend.services import annotation_service, storage_service

# Outcomes that count against the claim, used to highlight the right boxes.
_ADVERSE = {"MISSING", "SHORTFALL", "UNWANTED_PRESENT"}

_OUTCOME_WORDS = {
    "VERIFIED_PRESENT": "was visible in your photo",
    "MISSING": "could not be found in your photo",
    "SHORTFALL": "appeared fewer times than expected",
    "UNWANTED_PRESENT": "was found even though you asked for it to be left out",
    "INCONCLUSIVE": "could not be judged from this photo",
    "CORRECTLY_ABSENT": "was correctly left out",
}

_ATTRIBUTION_WORDS = {
    "IN_TRANSIT": "The package changed between leaving the restaurant and reaching your door.",
    "AFTER_HANDOVER": "The package matched its delivery photo, so it was intact when it arrived.",
    "NONE": "The package looked the same at every stage of its journey.",
    "UNATTRIBUTED": "Only part of the journey could be compared, so where the change happened is unknown.",
}


def _findings(complaint: Complaint) -> List[Dict[str, Any]]:
    return [
        finding
        for inference in complaint.inference_results
        for finding in (inference.raw_detections or {}).get("findings", [])
    ]


def _detections(complaint: Complaint) -> List[Dict[str, Any]]:
    for inference in complaint.inference_results:
        raw = inference.raw_detections or {}
        if raw.get("detections"):
            return raw["detections"]
    return []


def _package_stages(complaint: Complaint) -> Optional[Dict[str, Any]]:
    for inference in complaint.inference_results:
        raw = inference.raw_detections or {}
        if raw.get("stage_dispatch_to_delivery") or raw.get("stage_delivery_to_complaint"):
            return {
                "attribution": raw.get("attribution"),
                "note": raw.get("attribution_note"),
                "dispatch_to_delivery": raw.get("stage_dispatch_to_delivery"),
                "delivery_to_complaint": raw.get("stage_delivery_to_complaint"),
            }
    return None


def reasoning_lines(complaint: Complaint) -> List[str]:
    """The decision, restated as the specific observations behind it.

    Plain sentences, no jargon and no percentages where a word will do -- this
    is shown to a customer, not only to an operator.
    """
    lines: List[str] = []

    for finding in _findings(complaint):
        phrase = _OUTCOME_WORDS.get(finding.get("outcome", ""))
        if not phrase:
            continue

        name = finding.get("detector_class", "the item")
        dish = finding.get("item_name")
        where = f" in your {dish}" if dish else ""

        if finding.get("outcome") == "SHORTFALL":
            lines.append(
                f"We expected {finding.get('expected_count')} × {name}{where} "
                f"and found {finding.get('detected_count')}."
            )
        else:
            lines.append(f"{name.capitalize()}{where} {phrase}.")

    stages = _package_stages(complaint)
    if stages:
        lines.append(
            _ATTRIBUTION_WORDS.get(stages.get("attribution", ""), "")
            or stages.get("note", "")
        )

    for inference in complaint.inference_results:
        if inference.status != "SUCCESS":
            lines.append(
                f"The {inference.model_name.replace('_', ' ')} check could not run"
                f"{': ' + inference.error_message if inference.error_message else '.'}"
            )

    return [line for line in lines if line]


def build(
    db: Session,
    complaint: Complaint,
    include_visual: bool,
    include_transcript: bool = False,
) -> Dict[str, Any]:
    """Assemble the explanation for one complaint."""
    decision = complaint.decisions[-1] if complaint.decisions else None

    report: Dict[str, Any] = {
        "complaint_id": complaint.id,
        "complaint_number": complaint.complaint_number,
        "category": complaint.category,
        "status": complaint.status,
        "closure_reason": complaint.closure_reason,
        "claim_magnitude": complaint.claim_magnitude,
        "decision": decision.decision if decision else None,
        "refund_amount": str(decision.recommended_refund_amount) if decision else "0.00",
        "summary": decision.explanation if decision else None,
        "reasoning": reasoning_lines(complaint),
        "visual_included": include_visual,
        # Always safe to show: what each model concluded, in one line each.
        "models": [
            {
                "model_name": i.model_name,
                "summary_verdict": i.summary_verdict,
                "confidence": float(i.confidence),
                "status": i.status,
                "duration_ms": float(i.duration_ms),
                "error_message": i.error_message,
            }
            for i in complaint.inference_results
        ],
    }

    if not include_visual:
        return report

    order = complaint.order
    findings = _findings(complaint)
    detections = _detections(complaint)
    complaint_photo = complaint.evidence_items[-1] if complaint.evidence_items else None

    def entry(row, label):
        if row is None:
            return None
        return {
            "label": label,
            "url": storage_service.public_url(row.storage_path),
            "captured_at": row.created_at,
            "capture_source": getattr(row, "capture_source", None),
            "quality": getattr(row, "quality_report", None),
        }

    dispatch = next(
        (e for e in order.evidence_items
         if e.evidence_type == EvidenceType.RESTAURANT_DISPATCH.value), None
    )
    delivery = next(
        (e for e in order.evidence_items
         if e.evidence_type == EvidenceType.DELIVERY_COMPLETION.value), None
    )

    annotated_url = None
    if detections and complaint_photo is not None:
        rendered = annotation_service.render(
            complaint_photo.storage_path,
            detections,
            highlighted_classes=[
                f["detector_class"] for f in findings if f.get("outcome") in _ADVERSE
            ],
        )
        if rendered:
            annotated_url = storage_service.public_url(rendered)

    report.update({
        "annotated_url": annotated_url,
        "detection_count": len(detections),
        "findings": findings,
        "package_stages": _package_stages(complaint),
        "chain": [
            item for item in (
                entry(dispatch, "Packed at the restaurant"),
                entry(delivery, "Handed over at your door"),
                entry(complaint_photo, "Your photo"),
            ) if item
        ],
    })

    if include_transcript and complaint.conversation:
        conversation = complaint.conversation
        report["conversation"] = {
            "id": conversation.id,
            "status": conversation.status,
            "llm_model": conversation.llm_model,
            "llm_routing": conversation.llm_routing,
            "messages": [
                {
                    "role": m.role,
                    "message_type": m.message_type,
                    "content": m.content,
                    "created_at": m.created_at,
                }
                for m in conversation.messages
            ],
        }

    return report
