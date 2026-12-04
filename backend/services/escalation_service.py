"""Who reaches a person, and who does not.

The rule this module exists to enforce: **route on the strength of the case,
never on the customer's persistence.**

The temptation is "rejected twice, so offer a human". That routes on the wrong
signal. A `REJECTED` verdict means the models were *confident* and the evidence
contradicted the claim; the retry *added* evidence, so two confident rejections
are not more doubtful than one. Meanwhile pressing on costs the customer
nothing and is uncorrelated with being right -- so a persistence-based route
makes the admin queue the default path and the automation decorative. That is
the failure mode section 7 of the design doc was written to avoid.

The signal that *does* predict a wrong answer is the system's own uncertainty,
and the decision engine already escalates on it: nine paths return
MANUAL_REVIEW or ESCALATED on low confidence, and this module never sees them.

What is left is a *confident* final rejection, and two things decide it:

**Stake** -- the cost of being wrong. A whole-dish claim, a food-safety claim,
or a large refund is worth a person's time even at low confidence of error.
A missing sachet is not.

**Standing** -- a customer in good standing has earned the benefit of the
doubt. One with a history of disproved claims has spent it. The trust ledger
already holds this, which is the whole reason it exists.

Neither is a secret: both are explained to the customer in plain language, and
the verdict and its full reasoning are shown *first* in every case. Most
dissatisfaction is "I do not understand why", which an explanation answers and
a review queue does not.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from backend.models.entities import Complaint
from backend.models.enums import ClaimMagnitude, ComplaintCategory, ComplaintStatus
from backend.services import settings_service

logger = logging.getLogger(__name__)


def assess_eligibility(
    db: Session,
    complaint: Complaint,
    decision,
    customer_trust: Decimal,
) -> Tuple[bool, str]:
    """Whether a confident final rejection may still reach a person, and why.

    Returns `(eligible, reason)`. The reason is for the ledger and the admin
    queue -- the customer is told something kinder and shorter.

    Note what is *not* consulted: `attempt_count`. Having been rejected twice
    is the precondition for being here at all, not a qualification.
    """
    # Food safety is never only about the money. A contaminant that the model
    # was confident was absent is still the claim most expensive to get wrong.
    if complaint.category == ComplaintCategory.FOREIGN_OBJECT.value:
        return True, "Food-safety claim: reviewed regardless of confidence."

    if complaint.claim_magnitude == ClaimMagnitude.MAJOR.value:
        return True, "Major claim: a whole line item was reported."

    threshold = Decimal(str(settings_service.get_float(
        db, settings_service.ESCALATION_REFUND_THRESHOLD, 300.0
    )))
    at_stake = Decimal(decision.refund_amount or 0)
    # A rejection pays nothing, so the amount claimed is the order's own value
    # when the decision carries none.
    if at_stake <= 0 and complaint.order is not None:
        at_stake = Decimal(complaint.order.total_amount)
    if at_stake >= threshold:
        return True, f"Stake of {at_stake:.2f} is at or above {threshold:.2f}."

    floor = Decimal(str(settings_service.get_float(
        db, settings_service.TRUST_AUTO_APPROVE_FLOOR, 70.0
    )))
    if customer_trust >= floor:
        return True, f"Customer in good standing ({customer_trust:.0f} >= {floor:.0f})."

    return False, (
        f"Minor claim below the stake threshold from a customer at "
        f"{customer_trust:.0f}, under the floor of {floor:.0f}."
    )


class HumanReviewUnavailable(Exception):
    """A request for a person that cannot be granted, with a reason to show.

    Always carries text fit for a customer to read: section 7's rule is that a
    blocked route shows its reason rather than a dead or hidden button.
    """

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def request_human_review(db: Session, complaint: Complaint, actor_user_id: str) -> Complaint:
    """Send a rejected complaint to the admin queue, if the caps allow.

    Two caps, and they are different in kind:

    * **One request per complaint, unconditional.** Asking twice about the same
      complaint is not a second case, and this is never switchable -- a test
      asserts it holds even with the window cap disabled.
    * **One request per customer per window**, switchable off via
      `human_request_limit_enabled` so the flow can be exercised from a single
      account. Enforced by default.
    """
    if not complaint.human_review_eligible:
        raise HumanReviewUnavailable(
            "This decision was reached with high confidence from the photograph "
            "you provided, so it is not being sent for further review. The full "
            "reasoning is shown with the verdict."
        )

    if complaint.human_review_requested_at is not None:
        raise HumanReviewUnavailable(
            "This complaint has already been sent to our team. They will reply "
            "on it rather than on a second request."
        )

    if complaint.status not in (
        ComplaintStatus.REJECTED.value,
        ComplaintStatus.GOODWILL_RESOLVED.value,
    ):
        raise HumanReviewUnavailable(
            "This complaint is not in a state that can be sent for review."
        )

    limit_enforced = settings_service.get_bool(
        db, settings_service.HUMAN_REQUEST_LIMIT_ENABLED, True
    )
    if limit_enforced:
        window_days = settings_service.get_int(
            db, settings_service.HUMAN_REQUEST_WINDOW_DAYS, 7
        )
        since = datetime.utcnow() - timedelta(days=window_days)
        recent = (
            db.query(Complaint)
            .filter(
                Complaint.customer_id == complaint.customer_id,
                Complaint.human_review_requested_at.isnot(None),
                Complaint.human_review_requested_at >= since,
            )
            .order_by(Complaint.human_review_requested_at.desc())
            .first()
        )
        if recent is not None:
            next_at = recent.human_review_requested_at + timedelta(days=window_days)
            days_left = max(1, (next_at - datetime.utcnow()).days + 1)
            raise HumanReviewUnavailable(
                f"You have already asked for a review of complaint "
                f"{recent.complaint_number} recently. You can request another "
                f"in {days_left} day{'s' if days_left != 1 else ''}."
            )

    complaint.human_review_requested_at = datetime.utcnow()
    complaint.status = ComplaintStatus.ESCALATED.value
    db.commit()
    db.refresh(complaint)

    logger.info(
        "Human review requested for %s by user %s", complaint.complaint_number, actor_user_id
    )
    return complaint


def grievance_sentence(db: Session) -> Optional[str]:
    """The out-of-band route, or nothing at all.

    Returns None when no address is configured. An unmonitored address is worse
    than none: a route that nobody reads is a promise that will be broken, so
    the message simply omits it rather than inventing one.
    """
    address = (settings_service.get_setting(
        db, settings_service.GRIEVANCE_CONTACT_EMAIL, ""
    ) or "").strip()
    if not address:
        return None
    return (
        f"If you believe this decision is wrong, you can write to {address} "
        f"with your complaint number."
    )
