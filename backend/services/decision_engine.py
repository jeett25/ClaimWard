"""Turns what the models found into a decision, an amount and an explanation.

Everything that moves money lives here, and it is entirely deterministic. The
LLM orchestrator never reaches this module: it classifies and phrases, it does
not decide. Prompt injection in a complaint description therefore cannot
produce a refund.

Thresholds come from admin settings rather than literals -- the engine used to
hardcode 0.35/0.65 while `application_settings` rows sat unread in the
database.

The full rule set is documented in docs/COMPLAINT_SYSTEM_DESIGN.md sections 6
and 7.

Refund scope -- why some paths are proportional and some are not
----------------------------------------------------------------
**Refund proportionally when the evidence identifies the affected item; refund
the whole order when it cannot.**

Counting detections tells you exactly which dish is short and by how much, so
`_contents()` refunds that line and only that line. A spill, a foreign object
and a compromised package each establish that something is wrong *inside the
bag* without isolating what: a leaked curry soaks whatever it was packed
against, a contaminant makes the meal inedible rather than one dish of it, and
a package opened in transit compromises everything in it. There is no
defensible line to divide, so those three refund in full.

This asymmetry is deliberate and was reviewed -- it is not a proportional path
that somebody forgot to apply to the others. Tests pin both halves, because the
whole-order branches look like a bug at a glance.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.models.enums import ClaimMagnitude, ComplaintCategory, DecisionStatus
from backend.services import settings_service
from backend.services.verification_pipeline import VerificationOutcome


@dataclass
class Decision:
    status: DecisionStatus
    refund_amount: Decimal
    explanation: str
    confidence: float
    magnitude: Optional[ClaimMagnitude] = None
    # Which party the evidence points at, for the trust ledger in Phase 4.
    fault: Optional[str] = None            # RESTAURANT | DELIVERY_PARTNER | CUSTOMER | NONE
    # True when the models could not settle it and the outcome came from the
    # customer's history instead.
    unverifiable: bool = False
    details: Dict[str, Any] = field(default_factory=dict)


def _money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def apply_refund_cap(db: Session, decision: "Decision", order_total: Decimal) -> "Decision":
    """Cap what the automation may pay out without a person, in place.

    `max_refund_percentage` existed in the settings table from the start with
    **no readers at all** -- an admin could edit it and nothing happened, which
    is worse than the key not existing. It is a real control: the ceiling on an
    automated payout.

    Deliberately applied to the *automated* decision only, and not inside
    `refund_service`, so an admin override is not bound by it. An override
    exists precisely to handle the case the rules got wrong, and a cap a human
    cannot exceed would defeat it. What this bounds is what the system pays
    with nobody looking.

    Default is 100, so by default it changes nothing -- it is a lever to reach
    for, not a policy imposed now. It becomes load-bearing in Phase 2e, where
    summing a refund across several lines can approach the order's full value.
    """
    percentage = Decimal(str(settings_service.get_float(
        db, settings_service.MAX_REFUND_PERCENTAGE, 100.0
    )))
    if percentage >= Decimal("100") or decision.refund_amount <= 0:
        return decision

    ceiling = _money(Decimal(order_total) * percentage / Decimal("100"))
    if decision.refund_amount <= ceiling:
        return decision

    original = decision.refund_amount
    decision.refund_amount = ceiling
    decision.details["refund_capped_from"] = str(original)
    decision.details["refund_cap_percentage"] = str(percentage)
    # Said plainly rather than hidden: a customer who was told a dish costs 200
    # and received 150 is owed the reason.
    decision.explanation += (
        f" The refund was limited to {percentage:.0f}% of the order value "
        f"(₹{ceiling:.2f}); contact support if you believe more is owed."
    )
    return decision


def _line_price(finding: Dict[str, Any], lines) -> Decimal:
    line = next((l for l in lines if l.order_item_id == finding["order_item_id"]), None)
    if line is None:
        return Decimal("0.00")
    return Decimal(line.unit_price) * line.quantity


def evaluate(
    db: Session,
    outcome: VerificationOutcome,
    order,
    customer_trust: Decimal,
    goodwill_used: int = 0,
) -> Decision:
    """Decide a complaint from the verification outcome and the customer's history."""
    conf_high = settings_service.get_float(db, settings_service.CONFIDENCE_THRESHOLD_HIGH, 0.65)
    # The noise floor. A detector reporting "spill detected" at 0.02 has not
    # found a weak signal, it has found noise -- and routing that to a person
    # fills the review queue with nothing. Below this the positive detection is
    # disregarded and the other evidence decides.
    #
    # It does NOT turn low confidence into a rejection: the absence rule still
    # holds, a model cannot prove absence, so a disregarded detection falls
    # through to the neat/safe confidence check or to MANUAL_REVIEW, never
    # straight to REJECTED.
    #
    # This setting has been in the design doc's section 9 table since the
    # beginning and had no readers; leaving it dead meant the doc was lying.
    conf_low = settings_service.get_float(db, settings_service.CONFIDENCE_THRESHOLD_LOW, 0.35)
    trust_floor = Decimal(str(settings_service.get_float(
        db, settings_service.TRUST_AUTO_APPROVE_FLOOR, 70.0
    )))
    # Bottom of the Watch band. Below it a customer is High Risk, and an
    # unverifiable claim is refused outright rather than queued for a person:
    # there is no evidence to review, only a history of refuted claims.
    high_risk_floor = Decimal(str(settings_service.get_float(
        db, settings_service.TRUST_BAND_WATCH, 50.0
    )))
    goodwill_cap = settings_service.get_int(db, settings_service.GOODWILL_CAP_PER_WINDOW, 2)
    order_total = Decimal(order.total_amount)

    if outcome.status == "SCENE_MISMATCH":
        return Decision(
            status=DecisionStatus.REJECTED,
            refund_amount=Decimal("0.00"),
            explanation=(
                "The photograph does not appear to show the package that was "
                "delivered for this order, so the claim could not be verified "
                "against it."
            ),
            confidence=0.0,
            fault="CUSTOMER",
        )

    if not outcome.succeeded:
        return Decision(
            status=DecisionStatus.MANUAL_REVIEW,
            refund_amount=Decimal("0.00"),
            explanation=(
                "Automated verification could not complete "
                f"({outcome.error_message or 'unknown error'}). A member of the "
                "customer care team will review this."
            ),
            confidence=0.0,
            fault="NONE",
        )

    category = outcome.category

    if category == ComplaintCategory.FOREIGN_OBJECT.value:
        return _foreign_object(outcome, order_total, conf_high, conf_low)

    if category == ComplaintCategory.FOOD_SPILLAGE.value:
        return _spillage(outcome, order_total, conf_high, conf_low)

    if category == ComplaintCategory.DAMAGED_PACKAGING.value:
        return _packaging(outcome.primary, order_total)

    return _contents(db, outcome, order_total, customer_trust, trust_floor,
                     high_risk_floor, goodwill_used, goodwill_cap)


# ---------------------------------------------------------------------------
# Foreign object -- a reliable verdict, decided directly
# ---------------------------------------------------------------------------

def _attribute(outcome: VerificationOutcome) -> tuple[str, Optional[str], str]:
    """Who is at fault for a confirmed problem, from the package chain.

    The detector establishes *whether* something is wrong. The package chain
    is the only thing that can say *where* it happened, so a confirmed spill or
    contaminant in a package that was opened in transit belongs to the courier,
    and the same finding in a package that arrived sealed belongs to the
    kitchen.
    """
    package = outcome.package or {}
    if package.get("status") != "SUCCESS":
        return "RESTAURANT", None, ""

    attribution = package.get("attribution")
    if package.get("tampering_detected") and attribution == "IN_TRANSIT":
        return "DELIVERY_PARTNER", attribution, (
            " Your package was also found to have been opened between the "
            "restaurant and your door, so the delivery has been flagged."
        )
    if attribution == "NONE":
        return "RESTAURANT", attribution, (
            " Your package arrived sealed, so this happened before it left the "
            "restaurant."
        )
    return "RESTAURANT", attribution, ""


def _foreign_object(
    outcome: VerificationOutcome, order_total: Decimal,
    conf_high: float, conf_low: float = 0.0,
) -> Decision:
    result = outcome.primary
    fault, attribution, attribution_note = _attribute(outcome)
    contaminated = bool(result.get("is_contaminated"))
    contaminant_conf = float(result.get("contaminant_confidence", 0.0))
    safe_conf = float(result.get("safe_confidence", 0.0))

    # Noise, not a weak signal. Disregard the detection and let the rest of the
    # evidence speak; this never becomes a rejection on its own.
    if contaminated and contaminant_conf < conf_low:
        contaminated = False

    if contaminated and contaminant_conf >= conf_high:
        # Whole order, by policy (see the module docstring). A photograph
        # showing a foreign object cannot establish which dishes it touched,
        # and nobody eats the rest of a meal an insect came out of.
        return Decision(
            status=DecisionStatus.APPROVED,
            refund_amount=_money(order_total),
            explanation=(
                f"A foreign object was identified in your photo with "
                f"{contaminant_conf:.0%} confidence. Because this is a food safety "
                f"matter, the full order has been refunded.{attribution_note}"
            ),
            confidence=contaminant_conf,
            fault=fault,
            magnitude=ClaimMagnitude.MAJOR,
            details={"attribution": attribution},
        )

    if contaminated:
        return Decision(
            status=DecisionStatus.ESCALATED,
            refund_amount=Decimal("0.00"),
            explanation=(
                f"Something was flagged in your photo, but not clearly enough to "
                f"decide automatically ({contaminant_conf:.0%} confidence). A "
                f"specialist is reviewing it."
            ),
            confidence=contaminant_conf,
            fault="NONE",
        )

    if safe_conf >= conf_high:
        return Decision(
            status=DecisionStatus.REJECTED,
            refund_amount=Decimal("0.00"),
            explanation=(
                f"The food in your photo was examined and no foreign object or "
                f"insect was found ({safe_conf:.0%} confidence)."
            ),
            confidence=safe_conf,
            fault="CUSTOMER",
        )

    return Decision(
        status=DecisionStatus.MANUAL_REVIEW,
        refund_amount=Decimal("0.00"),
        explanation=(
            "The photo was not clear enough to reach a conclusion. A member of "
            "the customer care team will take a look."
        ),
        confidence=float(result.get("confidence", 0.0)),
        fault="NONE",
    )


# ---------------------------------------------------------------------------
# Spillage -- reliable verdict; the package chain attributes fault
# ---------------------------------------------------------------------------

def _spillage(
    outcome: VerificationOutcome, order_total: Decimal,
    conf_high: float, conf_low: float = 0.0,
) -> Decision:
    result = outcome.primary
    fault, attribution, attribution_note = _attribute(outcome)
    spilled = bool(result.get("spill_detected"))
    spill_conf = float(result.get("spill_confidence", 0.0))
    neat_conf = float(result.get("neat_confidence", 0.0))

    # Same noise floor as the contaminant path.
    if spilled and spill_conf < conf_low:
        spilled = False

    if spilled and spill_conf >= conf_high:
        # Whole order, by policy (see the module docstring). A photograph of a
        # spill inside a bag cannot tell you which containers leaked or what
        # the leak reached, so there is no honest line to apportion against.
        return Decision(
            status=DecisionStatus.APPROVED,
            refund_amount=_money(order_total),
            explanation=(
                f"Spilled food was confirmed in your photo with {spill_conf:.0%} "
                f"confidence, and the order has been refunded.{attribution_note}"
            ),
            confidence=spill_conf,
            fault=fault,
            magnitude=ClaimMagnitude.MAJOR,
            details={"attribution": attribution},
        )

    if spilled:
        return Decision(
            status=DecisionStatus.MANUAL_REVIEW,
            refund_amount=Decimal("0.00"),
            explanation=(
                f"A possible spill was detected but not clearly enough to decide "
                f"automatically ({spill_conf:.0%} confidence). A reviewer will "
                f"check the photo."
            ),
            confidence=spill_conf,
            fault="NONE",
        )

    if neat_conf >= conf_high:
        return Decision(
            status=DecisionStatus.REJECTED,
            refund_amount=Decimal("0.00"),
            explanation=(
                f"The containers in your photo appear intact with no spill "
                f"({neat_conf:.0%} confidence)."
            ),
            confidence=neat_conf,
            fault="CUSTOMER",
        )

    return Decision(
        status=DecisionStatus.MANUAL_REVIEW,
        refund_amount=Decimal("0.00"),
        explanation=(
            "The condition of the containers could not be determined from this "
            "photo. A reviewer will take a look."
        ),
        confidence=float(result.get("confidence", 0.0)),
        fault="NONE",
    )


# ---------------------------------------------------------------------------
# Packaging -- the two-stage chain decides who is at fault
# ---------------------------------------------------------------------------

def _packaging(result: Dict[str, Any], order_total: Decimal) -> Decision:
    attribution = result.get("attribution", "UNATTRIBUTED")
    confidence = float(result.get("confidence", 0.0))

    if attribution == "IN_TRANSIT":
        # Whole order, by policy (see the module docstring). The package is the
        # unit of evidence here: one opened in transit compromises everything
        # inside it, and which items were interfered with is exactly what the
        # photographs cannot show.
        return Decision(
            status=DecisionStatus.APPROVED,
            refund_amount=_money(order_total),
            explanation=(
                "Your package was photographed when it left the restaurant and "
                "again at your door, and its condition changed in between. The "
                "order has been refunded and the delivery has been flagged."
            ),
            confidence=confidence,
            fault="DELIVERY_PARTNER",
            magnitude=ClaimMagnitude.MAJOR,
            details={"attribution": attribution},
        )

    if attribution == "AFTER_HANDOVER":
        return Decision(
            status=DecisionStatus.REJECTED,
            refund_amount=Decimal("0.00"),
            explanation=(
                "Your package matched its dispatch photograph when it arrived at "
                "your door, so it was intact on delivery."
            ),
            confidence=confidence,
            fault="CUSTOMER",
            details={"attribution": attribution},
        )

    if attribution == "NONE":
        return Decision(
            status=DecisionStatus.REJECTED,
            refund_amount=Decimal("0.00"),
            explanation=(
                "Your package was compared at each stage of its journey and its "
                "condition did not change."
            ),
            confidence=confidence,
            fault="CUSTOMER",
            details={"attribution": attribution},
        )

    # Only one usable comparison: a change is visible but cannot be placed.
    if result.get("tampering_detected"):
        return Decision(
            status=DecisionStatus.ESCALATED,
            refund_amount=Decimal("0.00"),
            explanation=(
                "Your package does look different from its dispatch photograph, "
                "but the delivery photograph is missing, so we cannot tell when "
                "it changed. A specialist is reviewing this."
            ),
            confidence=confidence,
            fault="NONE",
            details={"attribution": attribution},
        )

    return Decision(
        status=DecisionStatus.REJECTED,
        refund_amount=Decimal("0.00"),
        explanation=(
            "Your package matches the photograph taken when it left the "
            "restaurant."
        ),
        confidence=confidence,
        fault="CUSTOMER",
        details={"attribution": attribution},
    )


# ---------------------------------------------------------------------------
# Order contents -- the only path that can be unverifiable
# ---------------------------------------------------------------------------

def _contents(
    db: Session,
    outcome: VerificationOutcome,
    order_total: Decimal,
    trust: Decimal,
    trust_floor: Decimal,
    high_risk_floor: Decimal,
    goodwill_used: int,
    goodwill_cap: int,
) -> Decision:
    findings = outcome.findings

    # 1. An excluded ingredient that was detected. Positive evidence, and the
    #    only content verdict that does not rest on absence.
    unwanted = [f for f in findings if f["outcome"] == "UNWANTED_PRESENT"]
    if unwanted:
        first = unwanted[0]
        # Every dish whose exclusion was ignored, not just the first. Two
        # dishes ordered "no cheese" with cheese in both is two failures, and
        # Rule A closes the order after one refund -- so paying for one would
        # leave the other permanently unrecoverable.
        # One refund per affected line, even if several exclusions on the same
        # dish were all ignored: the customer paid for the dish once.
        per_line = {
            f.get("order_item_id"): _line_price(f, outcome.lines) for f in unwanted
        }
        refund = sum(per_line.values(), Decimal("0.00"))
        if refund <= 0:
            refund = order_total
        names = ", ".join(sorted({f["detector_class"] for f in unwanted}))
        dishes = ", ".join(sorted({f["item_name"] for f in unwanted}))
        return Decision(
            status=DecisionStatus.APPROVED,
            refund_amount=_money(refund),
            explanation=(
                f"You asked for {dishes} without {names}, and {names} was "
                f"found in your photo. The restaurant did not follow the request "
                f"and the affected items have been refunded."
            ),
            confidence=max(0.8, float(first.get("confidence", 0.0))),
            fault="RESTAURANT",
            magnitude=ClaimMagnitude.MAJOR,
            details={"detector_class": first["detector_class"]},
        )

    discrepancies = [f for f in findings if f["outcome"] in ("MISSING", "SHORTFALL")]
    verified = [f for f in findings if f["outcome"] == "VERIFIED_PRESENT"]
    inconclusive = [f for f in findings if f["outcome"] == "INCONCLUSIVE"]

    # The package evidence stands on its own. It does not depend on the food
    # being legible in the customer's photograph: a package opened in transit
    # says something true about the claim either way.
    package = outcome.package or {}
    tampered = package.get("status") == "SUCCESS" and package.get("tampering_detected")
    attribution = package.get("attribution")

    # 2. Nothing was claimed that we could evaluate.
    if not findings:
        return Decision(
            status=DecisionStatus.MANUAL_REVIEW,
            refund_amount=Decimal("0.00"),
            explanation=(
                "This dish has no ingredients configured for automatic checking, "
                "so your complaint will be reviewed by a person."
            ),
            confidence=0.0,
            fault="NONE",
        )

    # 3. The photo told us nothing about the food.
    if not discrepancies and not verified and inconclusive:
        if tampered:
            # The package was opened before it reached them, which supports the
            # claim whatever the photo of the food shows.
            price = _line_price(inconclusive[0], outcome.lines)
            return Decision(
                status=DecisionStatus.APPROVED,
                refund_amount=_money(price if price > 0 else order_total),
                explanation=(
                    "Your photo was not clear enough to check the food itself, but "
                    "your package was found to have changed condition before it "
                    "reached you, which supports your report."
                ),
                confidence=0.75,
                magnitude=ClaimMagnitude.MAJOR,
                fault="DELIVERY_PARTNER" if attribution == "IN_TRANSIT" else "RESTAURANT",
                details={"attribution": attribution},
            )

        return Decision(
            status=DecisionStatus.MANUAL_REVIEW,
            refund_amount=Decimal("0.00"),
            explanation=(
                "The dish could not be clearly identified in your photo, and your "
                "package showed no sign of being opened, so no conclusion could be "
                "drawn. A clearer photo of the whole meal would help."
                if package.get("status") == "SUCCESS" else
                "The dish could not be clearly identified in your photo, so no "
                "conclusion could be drawn. A clearer photo of the whole meal "
                "would help."
            ),
            confidence=0.0,
            fault="NONE",
        )

    # 4. The claimed ingredient is visibly there.
    if not discrepancies:
        names = ", ".join(sorted({f["detector_class"] for f in verified}))
        return Decision(
            status=DecisionStatus.REJECTED,
            refund_amount=Decimal("0.00"),
            explanation=(
                f"Your photo shows {names} present in the order, so the item does "
                f"not appear to be missing."
            ),
            confidence=max(0.7, float(outcome.primary.get("confidence", 0.0))),
            fault="CUSTOMER",
        )

    # 5. Something is missing. A short count proves nothing on its own, so the
    #    package check decides whether the claim is credible.
    # `worst` no longer decides the amount -- see _total_proportional_refund.
    # It survives for the two things it is genuinely good for: the claim's
    # magnitude (MAJOR if any primary ingredient is involved) and the wording
    # of the explanation.
    worst = max(discrepancies, key=lambda f: (f["is_primary"], f["missing_count"]))
    magnitude = ClaimMagnitude.MAJOR if worst["is_primary"] else ClaimMagnitude.MINOR

    if tampered:
        refund = _total_proportional_refund(discrepancies, outcome.lines, order_total)
        missing_names = ", ".join(sorted({f["detector_class"] for f in discrepancies}))
        return Decision(
            status=DecisionStatus.APPROVED,
            refund_amount=_money(refund),
            explanation=(
                f"{missing_names} was missing from your photo, and your "
                f"package was also found to have changed condition in transit. "
                f"The claim is supported and ₹{refund:.2f} has been refunded."
            ),
            confidence=0.8,
            magnitude=magnitude,
            fault="DELIVERY_PARTNER" if attribution == "IN_TRANSIT" else "RESTAURANT",
            details={"attribution": attribution},
        )

    # 6. Package intact, so the contents cannot be confirmed either way. The
    #    dispatch photograph shows a sealed bag: there is no photographic record
    #    of what was packed. This is where the customer's history decides.
    return _unverifiable(worst, discrepancies, outcome, order_total, trust,
                         trust_floor, high_risk_floor, goodwill_used, goodwill_cap,
                         magnitude)


def _total_proportional_refund(
    findings: List[Dict[str, Any]], lines, order_total: Decimal
) -> Decimal:
    """Refund every discrepancy, not just the largest one.

    This used to collapse to a single `worst` finding before computing an
    amount, which **underpaid any order with more than one shortfall**. Two
    short burgers at 100 each produced one refund of 100, and the second
    finding -- already computed, already correct -- was discarded by `max()`.

    That was unrecoverable rather than merely stingy: `complaint_eligibility`
    refuses a further complaint once `refunded_amount > 0`, so the order closed
    permanently after the first partial refund and the customer had no route
    back for the rest. An appeal would not help either, since an appeal adjusts
    a trust score and never a refund.

    `_line_price` is looked up per finding, so two different dishes are each
    valued at their own price rather than at the first one's.

    The sum cannot run away: the caller caps it with `apply_refund_cap`, and
    `refund_service`'s atomic conditional update independently enforces
    Rule B -- cumulative refunds may never exceed `refundable_amount`.
    """
    # Several ingredients of the SAME line can each be short. Refunding per
    # ingredient would pay for one dish several times over, so each line
    # contributes at most its own worst finding.
    worst_per_line: Dict[str, Dict[str, Any]] = {}
    for finding in findings:
        key = finding.get("order_item_id") or ""
        current = worst_per_line.get(key)
        if current is None or _refund_weight(finding) > _refund_weight(current):
            worst_per_line[key] = finding

    total = Decimal("0.00")
    for finding in worst_per_line.values():
        total += _proportional_refund(
            finding, _line_price(finding, lines), order_total
        )
    return total


def _refund_weight(finding: Dict[str, Any]) -> tuple:
    """Which of two findings on one line should drive its refund."""
    expected = max(1, int(finding.get("expected_count", 1)))
    missing = max(0, int(finding.get("missing_count", 0)))
    return (bool(finding.get("is_primary")), missing / expected)


def _proportional_refund(finding: Dict[str, Any], line_price: Decimal, order_total: Decimal) -> Decimal:
    """Refund in proportion to what is actually missing.

    A customer short one piece of eight should not get the whole dish free.
    An item detected zero times is treated as wholly absent.
    """
    base = line_price if line_price > 0 else order_total
    expected = max(1, int(finding.get("expected_count", 1)))
    missing = max(0, int(finding.get("missing_count", 0)))

    if missing >= expected:
        return base
    return base * Decimal(missing) / Decimal(expected)


def _unverifiable(
    finding: Dict[str, Any],
    discrepancies: List[Dict[str, Any]],
    outcome: VerificationOutcome,
    order_total: Decimal,
    trust: Decimal,
    trust_floor: Decimal,
    high_risk_floor: Decimal,
    goodwill_used: int,
    goodwill_cap: int,
    magnitude: ClaimMagnitude,
) -> Decision:
    trusted = trust >= trust_floor
    high_risk = trust < high_risk_floor
    # `finding` still drives the wording; the amount covers every discrepancy.
    price = _line_price(finding, outcome.lines)

    # A High Risk customer gets nothing on an unverifiable claim, whatever its
    # size. This is the one place trust decides money, and it only applies
    # where the models could prove nothing either way: a confirmed insect,
    # spill or in-transit tamper is positive evidence and is paid out on its
    # own merits no matter who is claiming.
    if high_risk:
        return Decision(
            status=DecisionStatus.REJECTED,
            refund_amount=Decimal("0.00"),
            explanation=(
                "Your package arrived sealed and intact, so what was inside it "
                "could not be checked from the photo. We are unable to settle "
                "unverified claims on this account. If you believe this is "
                "wrong, please contact customer care."
            ),
            confidence=0.0,
            magnitude=magnitude,
            unverifiable=True,
            fault="NONE",
            details={"trust_band": "HIGH_RISK"},
        )

    if magnitude == ClaimMagnitude.MAJOR:
        if not trusted:
            return Decision(
                status=DecisionStatus.ESCALATED,
                refund_amount=Decimal("0.00"),
                explanation=(
                    "Your package arrived sealed and intact, so what was inside it "
                    "could not be checked from the photo. Because of your recent "
                    "claim history this needs a person to look at it."
                ),
                confidence=0.0,
                magnitude=magnitude,
                unverifiable=True,
                fault="NONE",
            )

        refund = _total_proportional_refund(discrepancies, outcome.lines, order_total)
        return Decision(
            status=DecisionStatus.APPROVED,
            refund_amount=_money(refund),
            explanation=(
                f"Your package arrived sealed, so we could not verify what was "
                f"inside it from the photo. Given your order history we have taken "
                f"your word for it and refunded ₹{refund:.2f}."
            ),
            confidence=0.0,
            magnitude=magnitude,
            unverifiable=True,
            fault="NONE",
        )

    # Minor: an ingredient rather than the dish. No money either way.
    if not trusted:
        return Decision(
            status=DecisionStatus.REJECTED,
            refund_amount=Decimal("0.00"),
            explanation=(
                "Your package arrived sealed and intact, so a missing ingredient "
                "could not be confirmed from the photo."
            ),
            confidence=0.0,
            magnitude=magnitude,
            unverifiable=True,
            fault="NONE",
        )

    if goodwill_used >= goodwill_cap:
        return Decision(
            status=DecisionStatus.REJECTED,
            refund_amount=Decimal("0.00"),
            explanation=(
                "Your package arrived sealed, so a missing ingredient could not be "
                "confirmed from the photo. We have already resolved several similar "
                "reports for you recently, so this one cannot be settled the same way."
            ),
            confidence=0.0,
            magnitude=magnitude,
            unverifiable=True,
            fault="NONE",
        )

    return Decision(
        status=DecisionStatus.GOODWILL,
        refund_amount=Decimal("0.00"),
        explanation=(
            f"We are sorry the {finding['detector_class']} was missing. Your package "
            f"arrived sealed so we could not verify it from the photo, but we have "
            f"raised it with the restaurant."
        ),
        confidence=0.0,
        magnitude=magnitude,
        unverifiable=True,
        fault="RESTAURANT",
        details={"goodwill_used": goodwill_used + 1},
    )
