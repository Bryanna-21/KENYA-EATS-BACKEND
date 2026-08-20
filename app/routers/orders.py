from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import models, schemas, mpesa
from ..auth import get_current_user, require_role
from ..database import get_db

router = APIRouter(prefix="/orders", tags=["orders"])


@router.post("", response_model=schemas.OrderOut, status_code=201)
def create_order(
    payload: schemas.OrderCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role(models.UserRole.customer)),
):
    hotel = db.query(models.Hotel).filter(models.Hotel.id == payload.hotel_id).first()
    if not hotel:
        raise HTTPException(status_code=404, detail="Hotel not found")
    if not hotel.is_open or not hotel.is_approved:
        raise HTTPException(status_code=400, detail="This hotel is not currently accepting orders")
    if not payload.items:
        raise HTTPException(status_code=400, detail="Order must contain at least one item")

    order = models.Order(
        customer_id=current_user.id,
        hotel_id=hotel.id,
        delivery_address=payload.delivery_address,
        delivery_lat=payload.delivery_lat,
        delivery_lng=payload.delivery_lng,
        payment_method=payload.payment_method,
        special_instructions=payload.special_instructions,
        delivery_fee=hotel.delivery_fee,
    )

    subtotal = 0.0
    for line in payload.items:
        item = db.query(models.MenuItem).filter(
            models.MenuItem.id == line.menu_item_id,
            models.MenuItem.hotel_id == hotel.id,
        ).first()
        if not item or not item.is_available:
            raise HTTPException(status_code=400, detail=f"Menu item {line.menu_item_id} unavailable")

        line_total = item.price * line.quantity
        subtotal += line_total
        order.items.append(models.OrderItem(
            menu_item_id=item.id,
            name_snapshot=item.name,
            price_snapshot=item.price,
            quantity=line.quantity,
        ))
        item.times_ordered += line.quantity

    if subtotal < hotel.min_order_amount:
        raise HTTPException(
            status_code=400,
            detail=f"Order subtotal KES {subtotal:.0f} is below this hotel's minimum of KES {hotel.min_order_amount:.0f}",
        )

    order.subtotal = subtotal
    order.total_amount = subtotal + hotel.delivery_fee

    db.add(order)
    db.commit()
    db.refresh(order)

    if payload.payment_method == models.PaymentMethod.mpesa:
        if not payload.mpesa_phone:
            raise HTTPException(status_code=400, detail="mpesa_phone is required for M-Pesa payment")
        result = mpesa.initiate_stk_push(payload.mpesa_phone, order.total_amount, order.id)
        order.mpesa_checkout_request_id = result.get("checkout_request_id")
        order.payment_status = models.PaymentStatus.pending
        db.commit()
        db.refresh(order)
    elif payload.payment_method == models.PaymentMethod.cash_on_delivery:
        order.payment_status = models.PaymentStatus.unpaid
        db.commit()
        db.refresh(order)

    return order


@router.get("", response_model=List[schemas.OrderOut])
def list_my_orders(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    """Returns orders relevant to the caller: their own as a customer,
    their hotels' orders as a vendor, or everything as an admin."""
    if current_user.role == models.UserRole.admin:
        return db.query(models.Order).order_by(models.Order.created_at.desc()).all()

    if current_user.role == models.UserRole.vendor:
        hotel_ids = [h.id for h in current_user.hotels]
        return (
            db.query(models.Order)
            .filter(models.Order.hotel_id.in_(hotel_ids))
            .order_by(models.Order.created_at.desc())
            .all()
        )

    return (
        db.query(models.Order)
        .filter(models.Order.customer_id == current_user.id)
        .order_by(models.Order.created_at.desc())
        .all()
    )


@router.get("/{order_id}", response_model=schemas.OrderOut)
def get_order(
    order_id: str,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    order = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    is_customer = order.customer_id == current_user.id
    is_vendor_owner = current_user.role == models.UserRole.vendor and order.hotel.owner_id == current_user.id
    is_admin = current_user.role == models.UserRole.admin
    if not (is_customer or is_vendor_owner or is_admin):
        raise HTTPException(status_code=403, detail="Not authorized to view this order")

    return order


@router.patch("/{order_id}/status", response_model=schemas.OrderOut)
def update_order_status(
    order_id: str,
    payload: schemas.OrderStatusUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    order = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    is_vendor_owner = current_user.role == models.UserRole.vendor and order.hotel.owner_id == current_user.id
    is_admin = current_user.role == models.UserRole.admin
    is_rider = current_user.role == models.UserRole.rider and order.rider_id == current_user.id
    if not (is_vendor_owner or is_admin or is_rider):
        raise HTTPException(status_code=403, detail="Not authorized to update this order")

    order.status = payload.status
    db.commit()
    db.refresh(order)
    return order


@router.post("/mpesa/callback")
def mpesa_callback(payload: dict, db: Session = Depends(get_db)):
    """
    Safaricom posts the STK push result here. This is intentionally
    unauthenticated (Safaricom calls it directly) — in production,
    lock it down by IP allowlist and validate the payload signature
    per Daraja docs.
    """
    try:
        stk_callback = payload["Body"]["stkCallback"]
        checkout_id = stk_callback["CheckoutRequestID"]
        result_code = stk_callback["ResultCode"]
    except (KeyError, TypeError):
        raise HTTPException(status_code=400, detail="Unrecognized callback payload")

    order = db.query(models.Order).filter(
        models.Order.mpesa_checkout_request_id == checkout_id
    ).first()
    if not order:
        return {"ResultCode": 0, "ResultDesc": "Accepted (no matching order)"}

    order.payment_status = models.PaymentStatus.paid if result_code == 0 else models.PaymentStatus.failed
    if order.payment_status == models.PaymentStatus.paid and order.status == models.OrderStatus.pending:
        order.status = models.OrderStatus.confirmed
    db.commit()

    return {"ResultCode": 0, "ResultDesc": "Accepted"}
