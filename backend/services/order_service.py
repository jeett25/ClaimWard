import uuid
from datetime import datetime
from decimal import Decimal
from typing import List, Optional
from sqlalchemy.orm import Session
from fastapi import HTTPException, status

from backend.models.entities import (
    Order, OrderItem, OrderStatusHistory, Restaurant, MenuItem,
    CustomerProfile, DeliveryPartnerProfile, RestaurantStaff, OrderEvidence,
    DeliveryAssignment, User
)
from backend.models.enums import OrderStatus, EvidenceType, UserRole, AssignmentStatus
from backend.schemas.customer import OrderCreate

VALID_RESTAURANT_TRANSITIONS = {
    OrderStatus.PLACED.value: [OrderStatus.RESTAURANT_ACCEPTED.value, OrderStatus.CANCELLED.value],
    OrderStatus.RESTAURANT_ACCEPTED.value: [OrderStatus.PREPARING.value, OrderStatus.CANCELLED.value],
    OrderStatus.PREPARING.value: [OrderStatus.READY_FOR_DISPATCH.value],
}

VALID_DELIVERY_TRANSITIONS = {
    OrderStatus.ASSIGNED.value: [OrderStatus.PICKED_UP.value],
    OrderStatus.PICKED_UP.value: [OrderStatus.OUT_FOR_DELIVERY.value],
    OrderStatus.OUT_FOR_DELIVERY.value: [OrderStatus.DELIVERED.value],
}

def generate_order_number() -> str:
    now = datetime.utcnow()
    rand_hex = uuid.uuid4().hex[:4].upper()
    return f"ORD-{now.strftime('%Y%m%d')}-{rand_hex}"

def create_order(db: Session, customer_user: User, order_in: OrderCreate) -> Order:
    customer_profile = db.query(CustomerProfile).filter(CustomerProfile.user_id == customer_user.id).first()
    if not customer_profile:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Customer profile not found.")

    restaurant = db.query(Restaurant).filter(Restaurant.id == order_in.restaurant_id, Restaurant.is_active == True).first()
    if not restaurant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found or inactive.")

    if not order_in.items:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cart cannot be empty.")

    # Validate items and calculate server-authoritative pricing
    menu_item_ids = [item.menu_item_id for item in order_in.items]
    menu_items = db.query(MenuItem).filter(
        MenuItem.id.in_(menu_item_ids),
        MenuItem.restaurant_id == restaurant.id,
        MenuItem.is_available == True,
        MenuItem.is_archived == False
    ).all()
    menu_map = {item.id: item for item in menu_items}

    if len(menu_map) != len(set(menu_item_ids)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="One or more items are unavailable, archived, or belong to a different restaurant."
        )

    subtotal = Decimal("0.00")
    order_items_to_create = []

    for item_in in order_in.items:
        m_item = menu_map[item_in.menu_item_id]
        line_total = m_item.price * item_in.quantity
        subtotal += line_total
        order_items_to_create.append({
            "menu_item_id": m_item.id,
            "item_name": m_item.name,
            "item_price": m_item.price,
            "quantity": item_in.quantity,
            "subtotal": line_total
        })

    delivery_fee = Decimal("30.00") if subtotal < Decimal("300.00") else Decimal("0.00")
    total_amount = subtotal + delivery_fee

    order = Order(
        order_number=generate_order_number(),
        customer_id=customer_profile.id,
        restaurant_id=restaurant.id,
        status=OrderStatus.PLACED.value,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        total_amount=total_amount,
        refundable_amount=total_amount,
        refunded_amount=Decimal("0.00"),
        delivery_address=order_in.delivery_address,
        special_instructions=order_in.special_instructions,
        placed_at=datetime.utcnow()
    )
    db.add(order)
    db.flush()

    for item_data in order_items_to_create:
        db.add(OrderItem(order_id=order.id, **item_data))

    # Audit history
    db.add(OrderStatusHistory(
        order_id=order.id,
        from_status=None,
        to_status=OrderStatus.PLACED.value,
        changed_by_user_id=customer_user.id,
        reason="Order placed by customer"
    ))

    db.commit()
    db.refresh(order)
    return order


def restaurant_update_order_status(
    db: Session, order_id: str, new_status: str, restaurant_user: User
) -> Order:
    staff = db.query(RestaurantStaff).filter(RestaurantStaff.user_id == restaurant_user.id).first()
    if not staff:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Actor is not restaurant staff.")

    order = db.query(Order).filter(Order.id == order_id).with_for_update().first()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")

    if order.restaurant_id != staff.restaurant_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot modify orders for another restaurant.")

    valid_next = VALID_RESTAURANT_TRANSITIONS.get(order.status, [])
    if new_status not in valid_next:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid transition from {order.status} to {new_status}."
        )

    # CRITICAL INVARIANT: Dispatch photo required before READY_FOR_DISPATCH
    if new_status == OrderStatus.READY_FOR_DISPATCH.value:
        dispatch_evidence = db.query(OrderEvidence).filter(
            OrderEvidence.order_id == order.id,
            OrderEvidence.evidence_type == EvidenceType.RESTAURANT_DISPATCH.value
        ).first()
        if not dispatch_evidence:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Dispatch blocked: Mandatory packed order photograph has not been uploaded."
            )
        order.dispatched_at = datetime.utcnow()

    prev_status = order.status
    order.status = new_status
    db.add(OrderStatusHistory(
        order_id=order.id,
        from_status=prev_status,
        to_status=new_status,
        changed_by_user_id=restaurant_user.id,
        reason=f"Status updated by restaurant staff to {new_status}"
    ))

    db.commit()
    db.refresh(order)
    return order


def delivery_accept_order(db: Session, order_id: str, delivery_user: User) -> Order:
    courier = db.query(DeliveryPartnerProfile).filter(DeliveryPartnerProfile.user_id == delivery_user.id).first()
    if not courier:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Delivery profile not found.")

    # Atomic lock on order row
    order = db.query(Order).filter(Order.id == order_id).with_for_update().first()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")

    if order.status != OrderStatus.READY_FOR_DISPATCH.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Order is not ready for delivery (current status: {order.status})."
        )

    if order.delivery_partner_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Order has already been assigned to another delivery partner."
        )

    order.delivery_partner_id = courier.id
    order.status = OrderStatus.ASSIGNED.value

    # Record assignment
    assignment = DeliveryAssignment(
        order_id=order.id,
        delivery_partner_id=courier.id,
        status=AssignmentStatus.ACCEPTED.value,
        assigned_at=datetime.utcnow()
    )
    db.add(assignment)

    db.add(OrderStatusHistory(
        order_id=order.id,
        from_status=OrderStatus.READY_FOR_DISPATCH.value,
        to_status=OrderStatus.ASSIGNED.value,
        changed_by_user_id=delivery_user.id,
        reason="Order accepted by delivery partner"
    ))

    db.commit()
    db.refresh(order)
    return order


def delivery_update_order_status(
    db: Session, order_id: str, new_status: str, delivery_user: User
) -> Order:
    courier = db.query(DeliveryPartnerProfile).filter(DeliveryPartnerProfile.user_id == delivery_user.id).first()
    if not courier:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Delivery profile not found.")

    order = db.query(Order).filter(Order.id == order_id).with_for_update().first()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")

    if order.delivery_partner_id != courier.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Order is not assigned to you.")

    valid_next = VALID_DELIVERY_TRANSITIONS.get(order.status, [])
    if new_status not in valid_next:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid transition from {order.status} to {new_status}."
        )

    # CRITICAL INVARIANT: Delivery photo required before DELIVERED
    if new_status == OrderStatus.DELIVERED.value:
        delivery_evidence = db.query(OrderEvidence).filter(
            OrderEvidence.order_id == order.id,
            OrderEvidence.evidence_type == EvidenceType.DELIVERY_COMPLETION.value
        ).first()
        if not delivery_evidence:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Delivery completion blocked: Mandatory delivery photograph has not been uploaded."
            )
        order.delivered_at = datetime.utcnow()

        # Update assignment completed_at
        assignment = db.query(DeliveryAssignment).filter(
            DeliveryAssignment.order_id == order.id,
            DeliveryAssignment.delivery_partner_id == courier.id
        ).first()
        if assignment:
            assignment.status = AssignmentStatus.COMPLETED.value
            assignment.completed_at = datetime.utcnow()

    prev_status = order.status
    order.status = new_status
    db.add(OrderStatusHistory(
        order_id=order.id,
        from_status=prev_status,
        to_status=new_status,
        changed_by_user_id=delivery_user.id,
        reason=f"Status updated by delivery partner to {new_status}"
    ))

    db.commit()
    db.refresh(order)
    return order
