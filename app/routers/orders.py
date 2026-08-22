import json
import logging
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .. import models, schemas, mpesa, audit
from ..auth import get_current_user, require_role
from ..config import settings
from ..database import get_db
from ..money import to_money, money_sum
from ..order_state_machine import validate_transition, IllegalTransitionError, UnauthorizedTransitionError
from ..rate_limit import rate_limit

logger = logging.getLogger("kenya_eats.orders")
router = APIRouter(prefix="/orders", tags=["orders"])


def _apply_transition(db: Session, order: models.Order, target: models.OrderStatus,
                       actor_role, actor_user_id: Optional[str], reason: Optional[str] = None):
    """Single choke point for every order status change: validates the
    move, records it in the immutable history table, and applies it.
    Every status change in the system goes through here -- there is no
    other code path that writes to order.status."""
    try:
        validate_transition(order.status, target, actor_role)
    except IllegalTransitionError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except UnauthorizedTransitionError as e:
        raise HTTPException(status_code=403, detail=str(e))

    db.add(models.OrderStatusHistory(
        order_id=order.id,
        previous_status=order.status,
        new_status=target,
        changed_by_user_id=actor_user_id,
        reason=reason,
    ))
    order.status = target


def _create_ledger_entries_for_paid_order(db: Session, order: models.Order, transaction_id: str):
    """Splits a successful customer payment into platform commission,
    vendor payout, and delivery fee -- as separate, queryable ledger
    rows rather than inferring the split from Order fields later."""
    commission = to_money(order.subtotal * Decimal(str(settings.PLATFORM_COMMISSION_RATE)))
    vendor_payout = to_money(order.subtotal - commission)

    db.add(models.LedgerEntry(
        order_id=order.id, transaction_id=transaction_id, hotel_id=order.hotel_id,
        entry_type=models.LedgerEntryType.customer_payment, amount=order.total_amount,
        description="Customer payment received",
    ))
    db.add(models.LedgerEntry(
        order_id=order.id, transaction_id=transaction_id, hotel_id=order.hotel_id,
        entry_type=models.LedgerEntryType.platform_commission, amount=commission,
        description=f"Platform commission @ {settings.PLATFORM_COMMISSION_RATE:.0%}",
    ))
    db.add(models.LedgerEntry(
        order_id=order.id, transaction_id=transaction_id, hotel_id=order.hotel_id,
        entry_type=models.LedgerEntryType.vendor_payout, amount=vendor_payout,
        description="Amount owed to vendor",
    ))
    if order.delivery_fee > 0:
        db.add(models.LedgerEntry(
            order_id=order.id, transaction_id=transaction_id, hotel_id=order.hotel_id,
            entry_type=models.LedgerEntryType.delivery_fee, amount=order.delivery_fee,
            description="Delivery fee owed to rider/logistics",
        ))


@router.post("", response_model=schemas.OrderOut, status_code=201,
             dependencies=[Depends(rate_limit("order_create", max_requests=10, window_seconds=60))])
def create_order(
    payload: schemas.OrderCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role(models.UserRole.customer)),
):
    hotel = db.query(models.Hotel).filter(models.Hotel.id == payload.hotel_id).first()
    if not hotel:
        raise HTTPException(status_code=404, detail="Hotel not found")
    if hotel.status != models.VendorStatus.approved:
        raise HTTPException(status_code=400, detail="This hotel is not currently accepting orders")
    if not hotel.is_open:
        raise HTTPException(status_code=400, detail="This hotel is currently closed")

    order = models.Order(
        customer_id=current_user.id,
        hotel_id=hotel.id,
        delivery_address=payload.delivery_address,
        delivery_lat=payload.delivery_lat,
        delivery_lng=payload.delivery_lng,
        payment_method=payload.payment_method,
        special_instructions=payload.special_instructions,
        delivery_fee=to_money(hotel.delivery_fee),
        status=models.OrderStatus.pending_payment,
    )

    subtotal = Decimal("0")
    # Lock each menu item row while reading price/availability so two
    # concurrent orders can't both read "available" a moment before one
    # of them (or a vendor edit) changes it. On SQLite (dev) this is a
    # no-op; on Postgres (production) it's a real row lock.
    for line in payload.items:
        item = (
            db.query(models.MenuItem)
            .filter(models.MenuItem.id == line.menu_item_id, models.MenuItem.hotel_id == hotel.id)
            .with_for_update()
            .first()
        )
        if not item or not item.is_available:
            raise HTTPException(status_code=400, detail=f"Menu item {line.menu_item_id} unavailable")

        line_total = to_money(item.price * line.quantity)
        subtotal += line_total
        order.items.append(models.OrderItem(
            menu_item_id=item.id,
            name_snapshot=item.name,
            price_snapshot=to_money(item.price),
            quantity=line.quantity,
        ))
        item.times_ordered += line.quantity

    subtotal = to_money(subtotal)
    if subtotal < hotel.min_order_amount:
        raise HTTPException(
            status_code=400,
            detail=f"Order subtotal KES {subtotal} is below this hotel's minimum of KES {hotel.min_order_amount}",
        )

    order.subtotal = subtotal
    order.total_amount = money_sum(subtotal, hotel.delivery_fee)

    db.add(order)
    db.flush()  # order.id available for the transaction row below

    if payload.payment_method == models.PaymentMethod.mpesa:
        if not payload.mpesa_phone:
            raise HTTPException(status_code=400, detail="mpesa_phone is required for M-Pesa payment")

        tx = models.PaymentTransaction(
            order_id=order.id, user_id=current_user.id, provider="mpesa",
            amount=order.total_amount, phone=payload.mpesa_phone,
            status=models.TransactionStatus.initiated,
        )
        db.add(tx)
        db.flush()

        try:
            result = mpesa.initiate_stk_push(payload.mpesa_phone, order.total_amount, order.id)
        except mpesa.InvalidPhoneNumberError as e:
            db.rollback()
            raise HTTPException(status_code=400, detail=str(e))
        except Exception:
            logger.exception("mpesa_stk_push_failed order_id=%s", order.id)
            tx.status = models.TransactionStatus.failed
            tx.result_description = "STK push request failed"
            db.commit()
            raise HTTPException(status_code=502, detail="Could not reach M-Pesa. Please try again shortly.")

        tx.checkout_request_id = result.get("checkout_request_id")
        tx.merchant_request_id = result.get("merchant_request_id")
        tx.status = models.TransactionStatus.pending
        order.payment_status = models.PaymentStatus.pending
        # NOTE: order.status stays pending_payment. It only becomes
        # "paid" when the M-Pesa callback confirms success -- never here.

    elif payload.payment_method == models.PaymentMethod.cash_on_delivery:
        order.payment_status = models.PaymentStatus.unpaid
        # Cash orders skip the online-payment step entirely; the vendor
        # accepts directly from pending_payment (see update_order_status).

    audit.record(db, current_user.id, "order.create", "order", order.id, detail=f"KES {order.total_amount}")
    db.commit()
    db.refresh(order)
    return order


@router.get("", response_model=List[schemas.OrderOut])
def list_my_orders(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    if current_user.role == models.UserRole.admin:
        return db.query(models.Order).order_by(models.Order.created_at.desc()).limit(500).all()

    if current_user.role == models.UserRole.vendor:
        hotel_ids = [h.id for h in current_user.hotels]
        return (
            db.query(models.Order)
            .filter(models.Order.hotel_id.in_(hotel_ids))
            .order_by(models.Order.created_at.desc())
            .limit(500)
            .all()
        )

    if current_user.role == models.UserRole.rider:
        return (
            db.query(models.Order)
            .filter(models.Order.rider_id == current_user.id)
            .order_by(models.Order.created_at.desc())
            .limit(500)
            .all()
        )

    return (
        db.query(models.Order)
        .filter(models.Order.customer_id == current_user.id)
        .order_by(models.Order.created_at.desc())
        .limit(500)
        .all()
    )


def _authorize_order_access(order: models.Order, user: models.User) -> bool:
    if user.role == models.UserRole.admin:
        return True
    if user.role == models.UserRole.customer:
        return order.customer_id == user.id
    if user.role == models.UserRole.vendor:
        return order.hotel.owner_id == user.id
    if user.role == models.UserRole.rider:
        return order.rider_id == user.id
    return False


@router.get("/{order_id}", response_model=schemas.OrderOut)
def get_order(
    order_id: str,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    order = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    if not _authorize_order_access(order, current_user):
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
    if not _authorize_order_access(order, current_user):
        raise HTTPException(status_code=403, detail="Not authorized to update this order")

    # Special case: cash-on-delivery orders never pass through "paid"
    # (there's no online payment event) -- the vendor accepts directly.
    if (
        order.status == models.OrderStatus.pending_payment
        and payload.status == models.OrderStatus.accepted
        and order.payment_method == models.PaymentMethod.cash_on_delivery
        and current_user.role in (models.UserRole.vendor, models.UserRole.admin)
    ):
        db.add(models.OrderStatusHistory(
            order_id=order.id, previous_status=order.status, new_status=payload.status,
            changed_by_user_id=current_user.id, reason=payload.reason,
        ))
        order.status = payload.status
    else:
        _apply_transition(db, order, payload.status, current_user.role, current_user.id, payload.reason)

    db.commit()
    db.refresh(order)
    return order


@router.post("/{order_id}/assign-rider", response_model=schemas.OrderOut)
def assign_rider(
    order_id: str,
    payload: schemas.RiderAssign,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    order = db.query(models.Order).filter(models.Order.id == order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    if not (current_user.role == models.UserRole.admin or
            (current_user.role == models.UserRole.vendor and order.hotel.owner_id == current_user.id)):
        raise HTTPException(status_code=403, detail="Not authorized to assign a rider to this order")

    rider = db.query(models.User).filter(
        models.User.id == payload.rider_id, models.User.role == models.UserRole.rider
    ).first()
    if not rider:
        raise HTTPException(status_code=404, detail="Rider not found")

    order.rider_id = rider.id
    _apply_transition(db, order, models.OrderStatus.rider_assigned, current_user.role, current_user.id)
    db.commit()
    db.refresh(order)
    return order


@router.post("/mpesa/callback")
def mpesa_callback(payload: dict, request: Request, db: Session = Depends(get_db)):
    """
    Safaricom posts the STK push result here. Intentionally
    unauthenticated (Safaricom calls it directly) -- in production,
    additionally restrict by IP allowlist at the network/proxy layer
    per Daraja's published callback IP ranges.

    Idempotency: keyed on CheckoutRequestID via PaymentTransaction. If
    this callback fires twice for the same transaction (Safaricom does
    retry callbacks), the second call is a no-op once the transaction
    is already in a terminal state -- it can never double-credit an
    order or fire fulfillment twice.
    """
    try:
        stk_callback = payload["Body"]["stkCallback"]
        checkout_id = stk_callback["CheckoutRequestID"]
        result_code = stk_callback["ResultCode"]
        result_desc = stk_callback.get("ResultDesc", "")
    except (KeyError, TypeError):
        logger.warning("mpesa_callback_malformed")
        raise HTTPException(status_code=400, detail="Unrecognized callback payload")

    tx = db.query(models.PaymentTransaction).filter(
        models.PaymentTransaction.checkout_request_id == checkout_id
    ).first()
    if not tx:
        logger.warning("mpesa_callback_unknown_checkout_id checkout_id=%s", checkout_id)
        # Return 200 regardless so Safaricom doesn't retry forever on
        # something we will never be able to match.
        return {"ResultCode": 0, "ResultDesc": "Accepted"}

    if tx.status in (models.TransactionStatus.success, models.TransactionStatus.failed,
                      models.TransactionStatus.cancelled):
        logger.info("mpesa_callback_duplicate_ignored checkout_id=%s status=%s", checkout_id, tx.status.value)
        return {"ResultCode": 0, "ResultDesc": "Already processed"}

    tx.result_code = str(result_code)
    tx.result_description = result_desc
    tx.callback_payload_json = json.dumps(payload)[:8000]  # cap stored size

    order = db.query(models.Order).filter(models.Order.id == tx.order_id).first()

    if result_code == 0:
        # Extract amount + receipt from CallbackMetadata and verify the
        # amount actually paid matches what we expect -- never trust
        # ResultCode==0 alone as proof the right amount was paid.
        items = {
            i.get("Name"): i.get("Value")
            for i in stk_callback.get("CallbackMetadata", {}).get("Item", [])
        }
        paid_amount = to_money(items.get("Amount", 0))
        tx.receipt_number = items.get("MpesaReceiptNumber")

        if order and paid_amount != order.total_amount:
            logger.error(
                "mpesa_amount_mismatch order_id=%s expected=%s paid=%s",
                order.id, order.total_amount, paid_amount,
            )
            tx.status = models.TransactionStatus.failed
            tx.result_description = f"Amount mismatch: expected {order.total_amount}, received {paid_amount}"
            db.commit()
            return {"ResultCode": 0, "ResultDesc": "Accepted"}

        tx.status = models.TransactionStatus.success
        if order and order.status == models.OrderStatus.pending_payment:
            order.payment_status = models.PaymentStatus.paid
            _apply_transition(db, order, models.OrderStatus.paid, "system", None, reason="M-Pesa payment confirmed")
            _create_ledger_entries_for_paid_order(db, order, tx.id)
    else:
        tx.status = models.TransactionStatus.failed
        if order and order.status == models.OrderStatus.pending_payment:
            order.payment_status = models.PaymentStatus.failed
            _apply_transition(db, order, models.OrderStatus.payment_failed, "system", None, reason=result_desc)

    db.commit()
    return {"ResultCode": 0, "ResultDesc": "Accepted"}
