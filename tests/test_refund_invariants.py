import pytest
import uuid
from decimal import Decimal
from datetime import datetime

from backend.database.session import SessionLocal, Base, engine
from backend.models.entities import (
    User, CustomerProfile, Restaurant, Order, OrderItem,
    Complaint, ComplaintDecision, RefundTransaction
)
from backend.models.enums import (
    UserRole, OrderStatus, ComplaintCategory, ComplaintStatus, FaultParty
)
from backend.services.refund_service import execute_refund_transaction, RefundPolicyViolation

@pytest.fixture(scope="module")
def db():
    Base.metadata.create_all(bind=engine)
    session = SessionLocal()
    yield session
    session.close()

@pytest.fixture
def test_setup(db):
    # Create isolated customer, restaurant, order
    uid = uuid.uuid4().hex[:6]
    user = User(
        email=f"cust_{uid}@test.local",
        password_hash="fakehash",
        role=UserRole.CUSTOMER.value,
        full_name=f"Customer {uid}"
    )
    db.add(user)
    db.flush()

    admin = User(
        email=f"admin_{uid}@test.local",
        password_hash="fakehash",
        role=UserRole.ADMIN.value,
        full_name=f"Admin {uid}"
    )
    db.add(admin)
    db.flush()

    cust_prof = CustomerProfile(user_id=user.id)
    db.add(cust_prof)

    restaurant = Restaurant(
        name=f"Rest_{uid}",
        address="123 Test Street",
        cuisine_type="Indian"
    )
    db.add(restaurant)
    db.flush()

    # Order of total ₹500.00
    order = Order(
        order_number=f"ORD-TEST-{uid}",
        customer_id=cust_prof.id,
        restaurant_id=restaurant.id,
        status="DELIVERED",
        subtotal=Decimal("470.00"),
        delivery_fee=Decimal("30.00"),
        total_amount=Decimal("500.00"),
        refundable_amount=Decimal("500.00"),
        refunded_amount=Decimal("0.00"),
        delivery_address="123 Delivery St"
    )
    db.add(order)
    db.flush()

    # Complaints for testing
    c1 = Complaint(
        complaint_number=f"CMP-1-{uid}",
        order_id=order.id,
        customer_id=cust_prof.id,
        category=ComplaintCategory.DAMAGED_PACKAGING.value,
        description="Damaged packaging test",
        status=ComplaintStatus.APPROVED.value
    )
    c2 = Complaint(
        complaint_number=f"CMP-2-{uid}",
        order_id=order.id,
        customer_id=cust_prof.id,
        category=ComplaintCategory.MISSING_FOOD_ITEM.value,
        description="Missing item test",
        status=ComplaintStatus.PENDING.value
    )
    db.add(c1)
    db.add(c2)
    db.commit()

    return {
        "user": user,
        "admin": admin,
        "order": order,
        "c1": c1,
        "c2": c2
    }


def test_1_full_refund_blocks_second_refund(db, test_setup):
    """
    Test 1:
    - Order total ₹500
    - Full refund ₹500
    - Second complaint requests ₹100
    - Additional refund must be ₹0 and fail with Rule A.
    """
    order = test_setup["order"]
    c1 = test_setup["c1"]
    c2 = test_setup["c2"]
    admin = test_setup["admin"]

    # First full refund: ₹500
    tx1, amt1 = execute_refund_transaction(
        db=db,
        order_id=order.id,
        complaint_id=c1.id,
        requested_amount=Decimal("500.00"),
        reason="Full refund for severe damage",
        actor=admin,
        idempotency_key=f"tx1-{uuid.uuid4().hex}"
    )
    assert amt1 == Decimal("500.00")
    assert order.refunded_amount == Decimal("500.00")

    # Second complaint requests ₹100
    with pytest.raises(RefundPolicyViolation) as exc_info:
        execute_refund_transaction(
            db=db,
            order_id=order.id,
            complaint_id=c2.id,
            requested_amount=Decimal("100.00"),
            reason="Second complaint request",
            actor=admin,
            idempotency_key=f"tx2-{uuid.uuid4().hex}"
        )
    assert "already been fully refunded" in str(exc_info.value)
    assert order.refunded_amount == Decimal("500.00")


def test_2_and_3_cumulative_refund_limits(db, test_setup):
    """
    Test 2 & 3:
    Order total ₹500
    - Partial refund ₹200
    - Second refund ₹300 (Total ₹500 permitted)
    - Exceeding request rejected
    """
    # Create fresh order
    uid = uuid.uuid4().hex[:6]
    order = Order(
        order_number=f"ORD-CUM-{uid}",
        customer_id=test_setup["order"].customer_id,
        restaurant_id=test_setup["order"].restaurant_id,
        status="DELIVERED",
        subtotal=Decimal("470.00"),
        delivery_fee=Decimal("30.00"),
        total_amount=Decimal("500.00"),
        refundable_amount=Decimal("500.00"),
        refunded_amount=Decimal("0.00"),
        delivery_address="123 Delivery St"
    )
    db.add(order)
    db.flush()

    c = test_setup["c1"]
    admin = test_setup["admin"]

    # First refund: ₹200
    tx1, amt1 = execute_refund_transaction(
        db=db,
        order_id=order.id,
        complaint_id=c.id,
        requested_amount=Decimal("200.00"),
        reason="Partial refund 1",
        actor=admin,
        idempotency_key=f"tx-cum-1-{uid}"
    )
    assert amt1 == Decimal("200.00")
    assert order.refunded_amount == Decimal("200.00")

    # Attempt exceeding refund: ₹400 (exceeds ₹300 remaining) -> MUST REJECT (Test 3)
    with pytest.raises(RefundPolicyViolation) as exc_info:
        execute_refund_transaction(
            db=db,
            order_id=order.id,
            complaint_id=c.id,
            requested_amount=Decimal("400.00"),
            reason="Exceeding request",
            actor=admin,
            idempotency_key=f"tx-cum-fail-{uid}"
        )
    assert "exceeds remaining refundable balance" in str(exc_info.value)
    assert order.refunded_amount == Decimal("200.00")

    # Second valid refund: ₹300 (Total = ₹500, permitted) -> Test 2
    tx2, amt2 = execute_refund_transaction(
        db=db,
        order_id=order.id,
        complaint_id=c.id,
        requested_amount=Decimal("300.00"),
        reason="Partial refund 2",
        actor=admin,
        idempotency_key=f"tx-cum-2-{uid}"
    )
    assert amt2 == Decimal("300.00")
    assert order.refunded_amount == Decimal("500.00")


def test_5_admin_override_cannot_bypass_full_refund(db, test_setup):
    """
    Test 5:
    Admin attempts to override full-refund restriction:
    Backend must reject additional monetary refund.
    """
    order = test_setup["order"]
    # Ensure order is fully refunded
    order.refunded_amount = Decimal("500.00")
    db.commit()

    admin = test_setup["admin"]
    c = test_setup["c2"]

    with pytest.raises(RefundPolicyViolation) as exc_info:
        execute_refund_transaction(
            db=db,
            order_id=order.id,
            complaint_id=c.id,
            requested_amount=Decimal("50.00"),
            reason="Admin manual override attempt beyond full refund",
            actor=admin,
            idempotency_key=f"tx-admin-bypass-{uuid.uuid4().hex}"
        )
    assert "already been fully refunded" in str(exc_info.value)


def test_6_idempotent_retry_prevents_duplicate_transactions(db, test_setup):
    """
    Test 6:
    Same refund request is retried with identical idempotency key:
    No duplicate ledger transaction is created and total is not double-counted.
    """
    uid = uuid.uuid4().hex[:6]
    order = Order(
        order_number=f"ORD-IDEMP-{uid}",
        customer_id=test_setup["order"].customer_id,
        restaurant_id=test_setup["order"].restaurant_id,
        status="DELIVERED",
        subtotal=Decimal("470.00"),
        delivery_fee=Decimal("30.00"),
        total_amount=Decimal("500.00"),
        refundable_amount=Decimal("500.00"),
        refunded_amount=Decimal("0.00"),
        delivery_address="123 Delivery St"
    )
    db.add(order)
    db.flush()

    c = test_setup["c1"]
    admin = test_setup["admin"]
    idem_key = f"idempotent-key-{uid}"

    # First execution
    tx1, amt1 = execute_refund_transaction(
        db=db,
        order_id=order.id,
        complaint_id=c.id,
        requested_amount=Decimal("150.00"),
        reason="First attempt",
        actor=admin,
        idempotency_key=idem_key
    )
    assert amt1 == Decimal("150.00")
    assert order.refunded_amount == Decimal("150.00")

    # Retry same request
    tx2, amt2 = execute_refund_transaction(
        db=db,
        order_id=order.id,
        complaint_id=c.id,
        requested_amount=Decimal("150.00"),
        reason="Retried attempt",
        actor=admin,
        idempotency_key=idem_key
    )
    assert tx2.id == tx1.id
    assert amt2 == Decimal("0.00")  # No additional refund charged
    assert order.refunded_amount == Decimal("150.00")  # Exactly ₹150, not ₹300!


import concurrent.futures

def test_4_concurrent_refund_race_safety(db, test_setup):
    """
    Test 4:
    Two simultaneous refund requests on the same order:
    Total refund must never exceed original refundable amount ₹500.
    """
    uid = uuid.uuid4().hex[:6]
    order = Order(
        order_number=f"ORD-RACE-{uid}",
        customer_id=test_setup["order"].customer_id,
        restaurant_id=test_setup["order"].restaurant_id,
        status="DELIVERED",
        subtotal=Decimal("470.00"),
        delivery_fee=Decimal("30.00"),
        total_amount=Decimal("500.00"),
        refundable_amount=Decimal("500.00"),
        refunded_amount=Decimal("0.00"),
        delivery_address="123 Delivery St"
    )
    db.add(order)
    db.commit()

    c = test_setup["c1"]
    admin = test_setup["admin"]

    # Plain values, captured before any thread starts. A Session is not
    # thread-safe, and these objects are bound to the fixture's session: after
    # the commit above they are expired, so reading `order.id` inside a worker
    # would fire a lazy SELECT on the parent session from another thread. Each
    # thread must touch only its own session.
    order_id = order.id
    complaint_id = c.id
    admin_id = admin.id

    def attempt_refund(req_amt, key):
        # Open separate DB session per thread
        thread_db = SessionLocal()
        try:
            actor = thread_db.query(User).filter(User.id == admin_id).first()
            tx, amt = execute_refund_transaction(
                db=thread_db,
                order_id=order_id,
                complaint_id=complaint_id,
                requested_amount=Decimal(str(req_amt)),
                reason="Concurrent refund race test",
                actor=actor,
                idempotency_key=key
            )
            return True, amt
        except RefundPolicyViolation as e:
            return False, str(e)
        finally:
            thread_db.close()

    # Launch two simultaneous ₹300 refund requests on a ₹500 order
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        f1 = executor.submit(attempt_refund, "300.00", f"race-1-{uid}")
        f2 = executor.submit(attempt_refund, "300.00", f"race-2-{uid}")
        r1 = f1.result()
        r2 = f2.result()

    # Exactly one must succeed and one must fail (since 300 + 300 = 600 > 500)
    successes = [r for r in [r1, r2] if r[0] is True]
    failures = [r for r in [r1, r2] if r[0] is False]

    assert len(successes) == 1
    assert len(failures) == 1
    assert "exceeds remaining refundable balance" in failures[0][1]

    # Verify final order state in DB, re-read rather than refreshed: the
    # winning write happened on a different session.
    db.expire_all()
    final = db.query(Order).filter(Order.id == order_id).first()
    assert final.refunded_amount == Decimal("300.00")


def test_fault_party_is_recorded_on_the_refund_row(db, test_setup):
    """Attribution survives as far as the money ledger.

    The three-photo chain exists to answer *who is responsible*, and until
    Phase 1c that answer was computed, used for the trust ledger, then thrown
    away before the refund was written. A platform that cannot say which party
    a refund should be charged back to cannot charge it back at all.
    """
    order = test_setup["order"]
    complaint = test_setup["c1"]
    admin = test_setup["admin"]

    tx, amount = execute_refund_transaction(
        db=db,
        order_id=order.id,
        complaint_id=complaint.id,
        requested_amount=Decimal("120.00"),
        reason="Package opened in transit",
        actor=admin,
        idempotency_key=f"fault-{uuid.uuid4().hex}",
        fault_party=FaultParty.DELIVERY_PARTNER.value,
    )

    assert amount == Decimal("120.00")
    assert tx.fault_party == "DELIVERY_PARTNER"

    # Reread from the database rather than trusting the in-session object:
    # the point of the change is that the column persists.
    reloaded = db.query(RefundTransaction).filter(RefundTransaction.id == tx.id).one()
    assert reloaded.fault_party == "DELIVERY_PARTNER"


def test_an_unattributed_refund_records_null_not_a_guess(db, test_setup):
    """No fault stated means NULL, which is not the same as "NONE".

    NULL is "we did not record it" -- an admin override that named no party,
    or a row written before the column existed. "NONE" is "the evidence ran
    and attributed nobody". Collapsing the two would make the distinction
    unrecoverable, and defaulting to RESTAURANT would put a guess into a
    financial ledger.
    """
    order = test_setup["order"]
    complaint = test_setup["c2"]
    admin = test_setup["admin"]

    tx, _ = execute_refund_transaction(
        db=db,
        order_id=order.id,
        complaint_id=complaint.id,
        requested_amount=Decimal("30.00"),
        reason="Goodwill, no party at fault established",
        actor=admin,
        idempotency_key=f"nofault-{uuid.uuid4().hex}",
    )

    assert tx.fault_party is None
