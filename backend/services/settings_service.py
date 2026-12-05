"""Runtime-configurable settings, backed by the application_settings table.

Everything the admin can tune lives here: the capture window, AI confidence
thresholds, quality-gate limits, the goodwill cap, the duplicate-detection
toggle, trust bands and every fraud-score weight.

Before this module the decision engine hardcoded 0.35/0.65 while
application_settings rows sat in the database unread. Nothing should read a
threshold from a literal again -- go through get_setting().

Values are stored as JSON under a {"value": ...} envelope, which is the shape
the original seed script wrote. A small in-process cache avoids a query per
lookup; it is invalidated whenever a setting is written.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from backend.models.entities import ApplicationSetting
from backend.models.enums import FraudEventType, FraudSubjectType, TrustBand

# ---------------------------------------------------------------------------
# Keys
# ---------------------------------------------------------------------------

# Evidence capture
CAPTURE_WINDOW_SECONDS = "capture_window_seconds"
DUPLICATE_DETECTION_ENABLED = "duplicate_detection_enabled"
SCENE_CONSISTENCY_FLOOR = "scene_consistency_floor"
# Allows choosing an image from disk instead of the live camera. An operational
# control, not a security boundary: the server can see a *claimed* capture
# source but cannot prove a photo came from a camera. The capture token is what
# actually resists API bypass.
DEV_UPLOAD_ENABLED = "dev_upload_enabled"
# Shows the customer *why* a decision was reached: annotated detections, the
# photo chain, the package comparison. On for a demonstration, where showing
# the boxes is the point; off in production, where handing a customer the
# model's internals tells them exactly what to game.
VISUAL_EVIDENCE_ENABLED = "visual_evidence_enabled"

# Photo quality gate
MAX_QUALITY_RETAKES = "max_quality_retakes"
BLUR_THRESHOLD = "blur_threshold"
MIN_BRIGHTNESS = "min_brightness"
MAX_BRIGHTNESS = "max_brightness"
MAX_CLIPPED_FRACTION = "max_clipped_fraction"
MIN_IMAGE_DIMENSION = "min_image_dimension"

# Ingredient counting
# How far a detected count may fall short of the expected one before it counts
# as a real discrepancy, as a fraction of what was expected.
COUNT_TOLERANCE_PERCENT = "count_tolerance_percent"

# Decision engine
CONFIDENCE_THRESHOLD_HIGH = "confidence_threshold_high"
CONFIDENCE_THRESHOLD_LOW = "confidence_threshold_low"
# AUTO_APPROVE_THRESHOLD was removed in Phase 2d. It had no readers and, unlike
# CONFIDENCE_THRESHOLD_LOW, no entry in the design doc's settings table -- so
# nothing promised it did anything, and a key an admin can edit to no effect is
# worse than no key. Any application_settings row left behind is inert, since
# get_all_settings iterates DEFAULTS.
MAX_RETRIES_BEFORE_ESCALATION = "max_retries_before_escalation"

# Escalation triage. A confident rejection reaches a person on the strength of
# the case, never on how hard the customer pushed: being rejected twice is free
# to them and uncorrelated with being right. See COMPLAINT_SYSTEM_DESIGN.md §7.
ESCALATION_REFUND_THRESHOLD = "escalation_refund_threshold"
HUMAN_REQUEST_WINDOW_DAYS = "human_request_window_days"
# Switches off ONLY the cross-complaint window, so the whole flow can be
# exercised from a single account. The one-request-per-complaint rule is
# unconditional and is not affected by this.
#
# An operational control, not a security boundary -- the same category as
# dev_upload_enabled. It defaults to True so that forgetting to switch it back
# cannot leave a deployment unlimited.
HUMAN_REQUEST_LIMIT_ENABLED = "human_request_limit_enabled"
# Shown when the ladder ends without a human. An unmonitored address is worse
# than none, so this is empty by default and the message omits the sentence
# entirely when it is unset.
GRIEVANCE_CONTACT_EMAIL = "grievance_contact_email"

# Periodic score recovery. Scores move *toward* 100 by a fixed step per
# interval rather than being reset to it: a reset makes the ledger gameable,
# because a subject could offend, wait out the interval and repeat
# indefinitely. fraud_events survives either way, but the derived score is what
# actually gates decisions, so a reset is functionally amnesia.
SCORE_REFRESH_INTERVAL_DAYS = "score_refresh_interval_days"
SCORE_REFRESH_RECOVERY_POINTS = "score_refresh_recovery_points"

# Days after a decided appeal before the same subject may raise another. If
# appealing is free it becomes the default path -- the same reasoning as the
# no-human-button-on-first-contact rule in section 7.
APPEAL_COOLDOWN_DAYS = "appeal_cooldown_days"

# Cross-order complaint velocity. The three gates in complaint_eligibility are
# per-order; nothing capped claims across *different* orders, so a customer
# between 100 and the High Risk floor at 50 could file without limit -- three
# disproved claims at -18 before anything tightened.
COMPLAINT_VELOCITY_CAP = "complaint_velocity_cap"
COMPLAINT_VELOCITY_DAYS = "complaint_velocity_days"

# Account-cycling defence: pay the first unverifiable claim, then make the
# account spent.
#
# The hole this closes is arithmetic. UNVERIFIABLE_MAJOR_PAID costs a customer
# -20, and the auto-approve floor is 70, so a fresh account at 100 lands on 80
# after its first unprovable payout -- still above the floor, so it can collect
# a second time, and only the third attempt is refused. A new account therefore
# got *two* free payouts.
#
# Below the order threshold the penalty is replaced by this larger one, sized
# to drop a fresh account under the auto-approve floor in a single step. The
# claim is still paid: an honest new customer with a genuinely unprovable
# missing dish is served immediately, with no human in the loop. What changes
# is that the account cannot do it twice, and the way back is clean orders
# (+1 each) rather than a new email.
#
# Why not simply refuse the first claim: a refusal escalates to a reviewer who,
# looking at a new account with a plausible complaint and no evidence either
# way, will usually approve it -- so it buys queue load rather than safety. And
# why not lower the starting score instead: "no history" is not "bad history",
# and a low starting score would also reject an honest new customer's *minor*
# goodwill claim, which is the wrong trade.
#
# Positive evidence is unaffected throughout. A confirmed contaminant, spill or
# in-transit tamper never consults trust and is paid on its own merits whoever
# is claiming.
UNVERIFIABLE_NEW_ACCOUNT_PENALTY = "unverifiable_new_account_penalty"
MIN_ORDERS_FOR_ESTABLISHED = "min_orders_for_established"
MAX_REFUND_PERCENTAGE = "max_refund_percentage"

# Trust / goodwill
TRUST_BAND_TRUSTED = "trust_band_trusted"
TRUST_BAND_WATCH = "trust_band_watch"
TRUST_AUTO_APPROVE_FLOOR = "trust_auto_approve_floor"
GOODWILL_CAP_PER_WINDOW = "goodwill_cap_per_window"
GOODWILL_WINDOW_DAYS = "goodwill_window_days"

FRAUD_WEIGHTS_KEY = "fraud_weights"


# ---------------------------------------------------------------------------
# Fraud score deltas
#
# One row per complaint outcome, three columns -- because a single outcome
# moves all three parties at once and in different directions. A claim proven
# false costs the customer 18 points while *clearing* the courier and the
# restaurant; the same event cannot be expressed by one number.
#
# Every complaint writes one row per party whatever the outcome, including the
# zeroes, so the ledger has no gaps.
#
# Customers and couriers accumulate few events, so -18 runs
# 100 -> 82 -> 64 -> 46: the third strike reaches Watch, the fourth High Risk.
# Restaurants process hundreds of orders, so their penalties are small and
# recovery is volume-proportional (+0.1 per clean order), which self-normalises
# by volume instead of punishing busy kitchens.
# ---------------------------------------------------------------------------

CUSTOMER = FraudSubjectType.CUSTOMER.value
DELIVERY = FraudSubjectType.DELIVERY_PARTNER.value
RESTAURANT = FraudSubjectType.RESTAURANT.value


def _deltas(customer: float, delivery: float, restaurant: float) -> Dict[str, float]:
    return {CUSTOMER: customer, DELIVERY: delivery, RESTAURANT: restaurant}


FRAUD_EVENT_DELTAS: Dict[str, Dict[str, float]] = {
    # --- complaint upheld --------------------------------------------------
    FraudEventType.RESTAURANT_FAULT_FOREIGN_OBJECT.value: _deltas(+2.0, 0.0, -3.0),
    FraudEventType.RESTAURANT_FAULT_MISSING_ITEM.value:   _deltas(+2.0, 0.0, -1.5),
    FraudEventType.RESTAURANT_FAULT_SPILLAGE.value:       _deltas(+2.0, 0.0, -1.5),
    FraudEventType.TAMPER_IN_TRANSIT.value:               _deltas(+2.0, -18.0, 0.0),

    # --- complaint refuted -------------------------------------------------
    FraudEventType.CLAIM_PROVEN_FALSE.value:              _deltas(-18.0, +0.5, +0.5),
    FraudEventType.CHANGED_AFTER_HANDOVER.value:          _deltas(-18.0, +1.0, +0.5),

    # --- unverifiable (ingredient model only) ------------------------------
    # The customer is never penalised for the first goodwill: the system could
    # not check the claim, which is not their fault. The repeat penalty and the
    # cap exist only because a free apology is otherwise infinitely repeatable.
    FraudEventType.GOODWILL_FIRST.value:                  _deltas(0.0, 0.0, -1.0),
    FraudEventType.GOODWILL_REPEAT.value:                 _deltas(-5.0, 0.0, -1.0),
    FraudEventType.UNVERIFIABLE_MAJOR_PAID.value:         _deltas(-20.0, 0.0, -0.5),

    # --- evidence integrity ------------------------------------------------
    FraudEventType.DUPLICATE_EVIDENCE_WARNING.value:      _deltas(0.0, 0.0, 0.0),
    FraudEventType.DUPLICATE_EVIDENCE_CLOSED.value:       _deltas(-10.0, 0.0, 0.0),
    FraudEventType.SCENE_MISMATCH_WARNING.value:          _deltas(0.0, 0.0, 0.0),
    FraudEventType.SCENE_MISMATCH_CLOSED.value:           _deltas(-10.0, 0.0, 0.0),

    # --- neutral / bookkeeping ---------------------------------------------
    # Nothing was proven either way: an unverifiable or unreadable claim must
    # never cost anyone points.
    FraudEventType.INCONCLUSIVE.value:                    _deltas(0.0, 0.0, 0.0),
    FraudEventType.PENDING_REVIEW.value:                  _deltas(0.0, 0.0, 0.0),
    # A rejection that offered another attempt. Zero on purpose, and listed
    # explicitly rather than relying on get_fraud_delta's 0.0 fallback, so an
    # admin reading the weights table can see it is intentional.
    FraudEventType.RETRY_OFFERED.value:                   _deltas(0.0, 0.0, 0.0),
    # Always passed as delta_override by the refresh job, computed from
    # score_refresh_recovery_points. Listed as zero so an admin editing the
    # weights cannot accidentally give every refresh a fixed delta as well.
    FraudEventType.PERIODIC_REFRESH.value:                _deltas(0.0, 0.0, 0.0),
    FraudEventType.COMPLAINT_ABANDONED.value:             _deltas(-2.0, 0.0, 0.0),
    FraudEventType.CLEAN_ORDER.value:                     _deltas(+1.0, +1.0, +0.1),

    # --- admin -------------------------------------------------------------
    # The delta is supplied per call; this row exists so the event type is
    # always present in the table.
    # A refund that a person judged should not have been paid is a stronger
    # signal than a model-disproved claim, hence -20 rather than -18.
    FraudEventType.ADMIN_OVERTURNED_APPROVAL.value:       _deltas(-20.0, 0.0, 0.0),
    FraudEventType.MANUAL_ADJUSTMENT.value:               _deltas(0.0, 0.0, 0.0),
}


DEFAULTS: Dict[str, Any] = {
    CAPTURE_WINDOW_SECONDS: 30,
    DUPLICATE_DETECTION_ENABLED: True,
    SCENE_CONSISTENCY_FLOOR: 0.20,
    # ON during development so the sample images in data/ can drive the flow on
    # a laptop. Turn OFF for the real presentation and for any deployment.
    DEV_UPLOAD_ENABLED: True,
    VISUAL_EVIDENCE_ENABLED: True,

    MAX_QUALITY_RETAKES: 3,
    # Variance of the Laplacian. Deliberately generous: set this too strict and
    # an honest customer in a dim room loops until the complaint is closed.
    BLUR_THRESHOLD: 60.0,
    MIN_BRIGHTNESS: 35.0,
    MAX_BRIGHTNESS: 225.0,
    MAX_CLIPPED_FRACTION: 0.40,
    # The detectors run at 512-768px and upscale, so a 300px photo is fine.
    # This only needs to catch thumbnails.
    MIN_IMAGE_DIMENSION: 200,

    # Purely proportional, with no minimum. An earlier "15%, never less than 1"
    # rule silently swallowed the commonest real complaint there is: three
    # burgers ordered, two delivered rounded to a tolerance of 1, so 2 >= 3-1
    # and the shortfall was reported as verified-present. The floor only ever
    # mattered for crowded plates, where 15% already exceeds 1 on its own.
    COUNT_TOLERANCE_PERCENT: 0.15,

    CONFIDENCE_THRESHOLD_HIGH: 0.65,
    CONFIDENCE_THRESHOLD_LOW: 0.35,
    MAX_RETRIES_BEFORE_ESCALATION: 2,
    MAX_REFUND_PERCENTAGE: 100,

    # Stake gate: at or above this refund value a confident rejection still
    # reaches a person, whatever the customer's standing. The cost of wrongly
    # refusing a large claim is high; wrongly refusing a missing sachet is noise.
    ESCALATION_REFUND_THRESHOLD: 300.0,
    HUMAN_REQUEST_WINDOW_DAYS: 7,
    HUMAN_REQUEST_LIMIT_ENABLED: True,
    GRIEVANCE_CONTACT_EMAIL: "",

    # ~3 months, and +15 per interval: a subject at 46 recovers 61 -> 76 -> 91
    # -> 100 over four intervals, which is genuine rehabilitation, while a
    # fresh -18 penalty still bites at any point along the way.
    SCORE_REFRESH_INTERVAL_DAYS: 90,
    SCORE_REFRESH_RECOVERY_POINTS: 15.0,
    APPEAL_COOLDOWN_DAYS: 30,
    COMPLAINT_VELOCITY_CAP: 3,
    COMPLAINT_VELOCITY_DAYS: 7,
    # -35 from a start of 100 lands on 65: under the 70 auto-approve floor, and
    # above the 50 High Risk floor -- so the next unprovable claim goes to a
    # person rather than being refused outright. Five clean orders at +1 each
    # restore the capability.
    UNVERIFIABLE_NEW_ACCOUNT_PENALTY: -35.0,
    # Delivered orders before a customer counts as established. Three is low
    # enough that a genuine customer is rarely affected, and each one is a meal
    # the attacker had to pay for.
    MIN_ORDERS_FOR_ESTABLISHED: 3,

    TRUST_BAND_TRUSTED: 75.0,
    TRUST_BAND_WATCH: 50.0,
    # Below this, nothing auto-approves: a major unverifiable claim goes to a
    # human and a minor one is refused.
    TRUST_AUTO_APPROVE_FLOOR: 70.0,
    GOODWILL_CAP_PER_WINDOW: 2,
    GOODWILL_WINDOW_DAYS: 30,

    FRAUD_WEIGHTS_KEY: FRAUD_EVENT_DELTAS,
}


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------

_cache: Dict[str, Any] = {}


def invalidate_cache() -> None:
    _cache.clear()


def get_setting(db: Session, key: str, default: Any = None) -> Any:
    """Read a setting, falling back to DEFAULTS and then to `default`."""
    if key in _cache:
        return _cache[key]

    row = db.query(ApplicationSetting).filter(
        ApplicationSetting.setting_key == key
    ).first()

    if row is not None and isinstance(row.setting_value, dict) and "value" in row.setting_value:
        value = row.setting_value["value"]
    elif row is not None:
        value = row.setting_value
    elif key in DEFAULTS:
        value = DEFAULTS[key]
    else:
        value = default

    _cache[key] = value
    return value


def get_int(db: Session, key: str, default: int = 0) -> int:
    try:
        return int(get_setting(db, key, default))
    except (TypeError, ValueError):
        return int(DEFAULTS.get(key, default))


def get_float(db: Session, key: str, default: float = 0.0) -> float:
    try:
        return float(get_setting(db, key, default))
    except (TypeError, ValueError):
        return float(DEFAULTS.get(key, default))


def get_decimal(db: Session, key: str, default: str = "0") -> Decimal:
    try:
        return Decimal(str(get_setting(db, key, default)))
    except Exception:
        return Decimal(str(DEFAULTS.get(key, default)))


def get_bool(db: Session, key: str, default: bool = False) -> bool:
    value = get_setting(db, key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def set_setting(db: Session, key: str, value: Any) -> ApplicationSetting:
    """Write a setting and drop the cache. Caller commits and audits."""
    row = db.query(ApplicationSetting).filter(
        ApplicationSetting.setting_key == key
    ).first()

    if row is None:
        row = ApplicationSetting(setting_key=key, setting_value={"value": value})
        db.add(row)
    else:
        row.setting_value = {"value": value}

    invalidate_cache()
    return row


def reset_to_defaults(db: Session) -> int:
    """Put every editable setting back to the value in DEFAULTS.

    Used by the 24-hour demonstration refresh. The admin Settings tab is live
    rather than a set of constants, which is the right design and also means a
    visitor can leave a threshold somewhere strange; without this, one person
    setting the refund ceiling to zero governs every complaint after them.

    Keys NOT in DEFAULTS are left alone, because the refresh keeps its own
    bookkeeping in this table and must not delete its own timestamp. The caller
    commits.
    """
    written = 0
    for key, value in DEFAULTS.items():
        set_setting(db, key, value)
        written += 1
    invalidate_cache()
    return written


def get_all_settings(db: Session) -> Dict[str, Any]:
    """Every known key with its effective value, for the admin Settings tab."""
    return {key: get_setting(db, key) for key in DEFAULTS}


# ---------------------------------------------------------------------------
# Derived helpers
# ---------------------------------------------------------------------------

def get_fraud_delta(db: Session, event_type: str, subject_type: str) -> Decimal:
    """The fixed delta for one outcome against one kind of party.

    Admin-edited values in application_settings override the defaults, so the
    weights can be tuned live without a deploy.
    """
    table = {k: dict(v) for k, v in FRAUD_EVENT_DELTAS.items()}
    stored = get_setting(db, FRAUD_WEIGHTS_KEY, None) if db is not None else None
    if isinstance(stored, dict):
        for event, deltas in stored.items():
            if isinstance(deltas, dict):
                table.setdefault(event, {}).update(deltas)

    return Decimal(str(table.get(event_type, {}).get(subject_type, 0.0)))


def get_trust_band(db: Session, score: Decimal) -> TrustBand:
    trusted = Decimal(str(get_float(db, TRUST_BAND_TRUSTED, 75.0)))
    watch = Decimal(str(get_float(db, TRUST_BAND_WATCH, 50.0)))

    if score >= trusted:
        return TrustBand.TRUSTED
    if score >= watch:
        return TrustBand.WATCH
    return TrustBand.HIGH_RISK


def is_trusted_for_auto_approval(db: Session, score: Decimal) -> bool:
    """Whether an unverifiable claim may be resolved without a human."""
    floor = Decimal(str(get_float(db, TRUST_AUTO_APPROVE_FLOOR, 70.0)))
    return score >= floor
