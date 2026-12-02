from decimal import Decimal
from typing import Optional, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import update
from fastapi import HTTPException, status
from backend.models.entities import Order, Complaint, RefundTransaction, User
from backend.models.enums import RefundStatus, ComplaintStatus

class RefundPolicyViolation(Exception):
    def __init__(self, message: str, code: str = "REFUND_ERROR"):
        super().__init__(message)
        self.message = message
        self.code = code

def execute_refund_transaction(
    db: Session,
    order_id: str,
    complaint_id: str,
    requested_amount: Decimal,
    reason: str,
    actor: User,
    idempotency_key: str,
    fault_party: Optional[str] = None,
) -> Tuple[RefundTransaction, Decimal]:
    """
    Executes a refund transaction with strict invariant enforcement:
    1. Check if idempotency_key already exists (idempotent retries).
    2. Atomic conditional database update to prevent race conditions on both Postgres and SQLite.
    3. Check Rule A: If already fully refunded, reject with standard message.
    4. Check Rule B: Cumulative refund <= refundable_amount.
    5. Record immutable RefundTransaction ledger entry.

    `fault_party` is a FaultParty value (or None when nothing was attributed,
    for instance an admin override that did not state one). It is recorded, not
    acted on: nothing here reads it to decide an amount. Attribution comes from
    the package chain in the decision engine, and this is the ledger that
    remembers it, so that charging a refund back to the right party is a
    reporting question later rather than an unanswerable one.
    """
    if requested_amount <= Decimal("0.00"):
        raise RefundPolicyViolation(
            "Refund amount must be strictly greater than zero.",
            code="INVALID_AMOUNT"
        )

    # 1. Check idempotency first
    existing_tx = db.query(RefundTransaction).filter(
        RefundTransaction.idempotency_key == idempotency_key
    ).first()
    if existing_tx:
        # Return existing transaction without duplicate charge/credit
        return existing_tx, Decimal("0.00")

    # 2. Inspect current order state
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order:
        raise RefundPolicyViolation("Order not found.", code="ORDER_NOT_FOUND")

    complaint = db.query(Complaint).filter(Complaint.id == complaint_id).first()
    if not complaint:
        raise RefundPolicyViolation("Complaint not found.", code="COMPLAINT_NOT_FOUND")

    # 3. Rule A pre-check: One full refund per order
    if order.refunded_amount >= order.refundable_amount:
        raise RefundPolicyViolation(
            "This order has already been fully refunded. Additional monetary refunds are not permitted.",
            code="ORDER_ALREADY_FULLY_REFUNDED"
        )

    # 4. Rule B pre-check: Cumulative refund limit
    remaining_refundable = order.refundable_amount - order.refunded_amount
    if requested_amount > remaining_refundable:
        raise RefundPolicyViolation(
            f"Requested refund (₹{requested_amount:.2f}) exceeds remaining refundable balance (₹{remaining_refundable:.2f}). Total refunds cannot exceed order value.",
            code="EXCEEDS_REFUNDABLE_AMOUNT"
        )

    # 5. Atomic conditional update to guarantee concurrency safety
    # Only increments if the new total remains <= refundable_amount
    stmt = (
        update(Order)
        .where(
            Order.id == order_id,
            Order.refunded_amount + requested_amount <= Order.refundable_amount,
            Order.refunded_amount < Order.refundable_amount
        )
        .values(refunded_amount=Order.refunded_amount + requested_amount)
    )
    result = db.execute(stmt)
    if result.rowcount == 0:
        db.rollback()
        # Refresh to inspect actual reason for failure
        refreshed_order = db.query(Order).filter(Order.id == order_id).first()
        if refreshed_order and refreshed_order.refunded_amount >= refreshed_order.refundable_amount:
            raise RefundPolicyViolation(
                "This order has already been fully refunded. Additional monetary refunds are not permitted.",
                code="ORDER_ALREADY_FULLY_REFUNDED"
            )
        else:
            cur_rem = (refreshed_order.refundable_amount - refreshed_order.refunded_amount) if refreshed_order else Decimal("0.00")
            raise RefundPolicyViolation(
                f"Requested refund (₹{requested_amount:.2f}) exceeds remaining refundable balance (₹{cur_rem:.2f}). Total refunds cannot exceed order value.",
                code="EXCEEDS_REFUNDABLE_AMOUNT"
            )

    # 6. Create ledger record
    tx = RefundTransaction(
        order_id=order.id,
        complaint_id=complaint.id,
        amount=requested_amount,
        status=RefundStatus.RECORDED.value,
        reason=reason,
        fault_party=fault_party,
        processed_by_user_id=actor.id,
        idempotency_key=idempotency_key
    )
    db.add(tx)
    db.commit()
    db.refresh(tx)
    db.refresh(order)

    return tx, requested_amount
