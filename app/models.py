import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean, CheckConstraint, Column, DateTime, Enum, ForeignKey, Index,
    Integer, Numeric, String, Text, UniqueConstraint
)
from sqlalchemy.orm import relationship

from .database import Base

# All money columns use Numeric(12, 2) + Python Decimal end-to-end, never
# float — float arithmetic on currency accumulates rounding error that is
# unacceptable for a payments system. Rounding rule: ROUND_HALF_UP to 2
# decimal places, applied explicitly wherever a computed amount is stored
# (see app/money.py).
MONEY = Numeric(12, 2)


def gen_id():
    return str(uuid.uuid4())


class UserRole(str, enum.Enum):
    customer = "customer"
    vendor = "vendor"       # owns/manages one or more hotels
    rider = "rider"         # delivery rider
    admin = "admin"         # platform admin


class VendorStatus(str, enum.Enum):
    pending_approval = "pending_approval"
    approved = "approved"
    suspended = "suspended"
    rejected = "rejected"


class OrderStatus(str, enum.Enum):
    pending_payment = "pending_payment"
    paid = "paid"
    accepted = "accepted"
    preparing = "preparing"
    ready_for_pickup = "ready_for_pickup"
    rider_assigned = "rider_assigned"
    picked_up = "picked_up"
    in_transit = "in_transit"
    delivered = "delivered"
    # failure states
    payment_failed = "payment_failed"
    cancelled = "cancelled"
    rejected = "rejected"
    delivery_failed = "delivery_failed"
    refunded = "refunded"


# Explicit legal state-machine transitions. Enforced in
# app/order_state_machine.py — kept here as the single source of truth
# for which states exist and roughly what "failure" states mean.
TERMINAL_ORDER_STATES = {
    OrderStatus.delivered, OrderStatus.cancelled, OrderStatus.rejected,
    OrderStatus.delivery_failed, OrderStatus.refunded, OrderStatus.payment_failed,
}


class PaymentStatus(str, enum.Enum):
    unpaid = "unpaid"
    pending = "pending"
    paid = "paid"
    failed = "failed"
    refunded = "refunded"


class PaymentMethod(str, enum.Enum):
    mpesa = "mpesa"
    cash_on_delivery = "cash_on_delivery"
    card = "card"


class TransactionStatus(str, enum.Enum):
    initiated = "initiated"
    pending = "pending"
    success = "success"
    failed = "failed"
    cancelled = "cancelled"
    reversed = "reversed"
    refunded = "refunded"


class LedgerEntryType(str, enum.Enum):
    customer_payment = "customer_payment"       # money in from customer
    platform_commission = "platform_commission"  # platform's cut
    vendor_payout = "vendor_payout"              # owed/paid to vendor
    delivery_fee = "delivery_fee"                # owed/paid to rider/logistics
    refund = "refund"                            # money back to customer


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=gen_id)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    phone = Column(String, unique=True, index=True, nullable=True)
    hashed_password = Column(String, nullable=False)
    role = Column(Enum(UserRole), default=UserRole.customer, nullable=False, index=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    failed_login_count = Column(Integer, default=0, nullable=False)
    locked_until = Column(DateTime, nullable=True)

    default_address = Column(String, nullable=True)
    default_lat = Column(Numeric(9, 6), nullable=True)
    default_lng = Column(Numeric(9, 6), nullable=True)

    hotels = relationship("Hotel", back_populates="owner")
    orders = relationship("Order", back_populates="customer", foreign_keys="Order.customer_id")
    reviews = relationship("Review", back_populates="user")

    __table_args__ = (
        CheckConstraint("failed_login_count >= 0", name="ck_users_failed_login_nonneg"),
    )


class RefreshToken(Base):
    """
    Opaque refresh tokens, stored hashed. Enables real revocation
    (logout, password change, admin-forced logout) instead of relying
    solely on short-lived access-token expiry.
    """
    __tablename__ = "refresh_tokens"

    id = Column(String, primary_key=True, default=gen_id)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    token_hash = Column(String, nullable=False, unique=True, index=True)
    issued_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    revoked_at = Column(DateTime, nullable=True)
    replaced_by_id = Column(String, nullable=True)  # rotation chain, for reuse detection


class Hotel(Base):
    __tablename__ = "hotels"

    id = Column(String, primary_key=True, default=gen_id)
    owner_id = Column(String, ForeignKey("users.id"), nullable=True)

    name = Column(String, nullable=False, index=True)
    description = Column(Text, nullable=True)
    cuisine_type = Column(String, nullable=True, index=True)
    town = Column(String, nullable=True, index=True)
    address = Column(String, nullable=True)
    lat = Column(Numeric(9, 6), nullable=True)
    lng = Column(Numeric(9, 6), nullable=True)
    phone = Column(String, nullable=True)
    image_url = Column(String, nullable=True)

    opening_time = Column(String, default="08:00", nullable=False)
    closing_time = Column(String, default="22:00", nullable=False)
    is_open = Column(Boolean, default=True, nullable=False)

    # `status` is the real source of truth; `is_approved` is a computed
    # convenience kept for API/frontend backward compatibility (see
    # schemas.HotelOut) rather than removed outright.
    status = Column(Enum(VendorStatus), default=VendorStatus.pending_approval, nullable=False, index=True)

    avg_prep_minutes = Column(Integer, default=25, nullable=False)
    delivery_fee = Column(MONEY, default=100, nullable=False)
    min_order_amount = Column(MONEY, default=0, nullable=False)

    rating_avg = Column(Numeric(3, 2), default=0, nullable=False)
    rating_count = Column(Integer, default=0, nullable=False)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    owner = relationship("User", back_populates="hotels")
    menu_items = relationship("MenuItem", back_populates="hotel", cascade="all, delete-orphan")
    orders = relationship("Order", back_populates="hotel")
    reviews = relationship("Review", back_populates="hotel")

    __table_args__ = (
        CheckConstraint("delivery_fee >= 0", name="ck_hotels_delivery_fee_nonneg"),
        CheckConstraint("min_order_amount >= 0", name="ck_hotels_min_order_nonneg"),
        CheckConstraint("rating_count >= 0", name="ck_hotels_rating_count_nonneg"),
        CheckConstraint("rating_avg >= 0 AND rating_avg <= 5", name="ck_hotels_rating_avg_range"),
        Index("ix_hotels_status_town", "status", "town"),
    )

    @property
    def is_approved(self) -> bool:
        return self.status == VendorStatus.approved


class MenuItem(Base):
    __tablename__ = "menu_items"

    id = Column(String, primary_key=True, default=gen_id)
    hotel_id = Column(String, ForeignKey("hotels.id"), nullable=False, index=True)

    name = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    category = Column(String, nullable=True, index=True)
    price = Column(MONEY, nullable=False)
    image_url = Column(String, nullable=True)

    is_available = Column(Boolean, default=True, nullable=False)
    is_vegetarian = Column(Boolean, default=False, nullable=False)
    spice_level = Column(Integer, default=0, nullable=False)
    calories = Column(Integer, nullable=True)

    times_ordered = Column(Integer, default=0, nullable=False)

    hotel = relationship("Hotel", back_populates="menu_items")

    __table_args__ = (
        CheckConstraint("price > 0", name="ck_menu_items_price_positive"),
        CheckConstraint("spice_level >= 0 AND spice_level <= 3", name="ck_menu_items_spice_range"),
        CheckConstraint("times_ordered >= 0", name="ck_menu_items_times_ordered_nonneg"),
    )


class Order(Base):
    __tablename__ = "orders"

    id = Column(String, primary_key=True, default=gen_id)
    customer_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    hotel_id = Column(String, ForeignKey("hotels.id"), nullable=False, index=True)
    rider_id = Column(String, ForeignKey("users.id"), nullable=True, index=True)

    status = Column(Enum(OrderStatus), default=OrderStatus.pending_payment, nullable=False, index=True)
    payment_method = Column(Enum(PaymentMethod), default=PaymentMethod.mpesa, nullable=False)
    payment_status = Column(Enum(PaymentStatus), default=PaymentStatus.unpaid, nullable=False, index=True)

    delivery_address = Column(String, nullable=False)
    delivery_lat = Column(Numeric(9, 6), nullable=True)
    delivery_lng = Column(Numeric(9, 6), nullable=True)
    delivery_fee = Column(MONEY, default=0, nullable=False)

    subtotal = Column(MONEY, default=0, nullable=False)
    total_amount = Column(MONEY, default=0, nullable=False)

    special_instructions = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    customer = relationship("User", back_populates="orders", foreign_keys=[customer_id])
    hotel = relationship("Hotel", back_populates="orders")
    items = relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")
    status_history = relationship("OrderStatusHistory", back_populates="order", cascade="all, delete-orphan")
    transactions = relationship("PaymentTransaction", back_populates="order", cascade="all, delete-orphan")
    ledger_entries = relationship("LedgerEntry", back_populates="order", cascade="all, delete-orphan")

    __table_args__ = (
        CheckConstraint("subtotal >= 0", name="ck_orders_subtotal_nonneg"),
        CheckConstraint("total_amount >= 0", name="ck_orders_total_nonneg"),
        CheckConstraint("delivery_fee >= 0", name="ck_orders_delivery_fee_nonneg"),
        Index("ix_orders_hotel_status", "hotel_id", "status"),
        Index("ix_orders_customer_created", "customer_id", "created_at"),
    )


class OrderStatusHistory(Base):
    """Immutable audit trail of every order state transition."""
    __tablename__ = "order_status_history"

    id = Column(String, primary_key=True, default=gen_id)
    order_id = Column(String, ForeignKey("orders.id"), nullable=False, index=True)
    previous_status = Column(Enum(OrderStatus), nullable=True)
    new_status = Column(Enum(OrderStatus), nullable=False)
    changed_by_user_id = Column(String, ForeignKey("users.id"), nullable=True)
    reason = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    order = relationship("Order", back_populates="status_history")


class OrderItem(Base):
    __tablename__ = "order_items"

    id = Column(String, primary_key=True, default=gen_id)
    order_id = Column(String, ForeignKey("orders.id"), nullable=False, index=True)
    menu_item_id = Column(String, ForeignKey("menu_items.id"), nullable=False)

    name_snapshot = Column(String, nullable=False)
    price_snapshot = Column(MONEY, nullable=False)
    quantity = Column(Integer, default=1, nullable=False)

    order = relationship("Order", back_populates="items")
    menu_item = relationship("MenuItem")

    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_order_items_qty_positive"),
        CheckConstraint("price_snapshot > 0", name="ck_order_items_price_positive"),
    )


class PaymentTransaction(Base):
    """
    One row per attempted payment event against an order (an order can
    have more than one, e.g. a failed attempt followed by a retry).
    This — not Order.payment_status — is the source of truth for what
    actually happened with money; Order.payment_status is a derived
    convenience field kept in sync when a transaction resolves.
    """
    __tablename__ = "payment_transactions"

    id = Column(String, primary_key=True, default=gen_id)
    order_id = Column(String, ForeignKey("orders.id"), nullable=False, index=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)

    provider = Column(String, default="mpesa", nullable=False)
    checkout_request_id = Column(String, nullable=True, unique=True, index=True)
    merchant_request_id = Column(String, nullable=True)

    amount = Column(MONEY, nullable=False)
    currency = Column(String(3), default="KES", nullable=False)
    phone = Column(String, nullable=False)

    status = Column(Enum(TransactionStatus), default=TransactionStatus.initiated, nullable=False, index=True)
    result_code = Column(String, nullable=True)
    result_description = Column(String, nullable=True)
    receipt_number = Column(String, nullable=True)

    # Raw callback metadata for audit/dispute resolution. Never store
    # provider API secrets here — this is the payload Safaricom sends,
    # not our credentials.
    callback_payload_json = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    order = relationship("Order", back_populates="transactions")

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_payment_tx_amount_positive"),
    )


class LedgerEntry(Base):
    """
    Immutable double-entry-style ledger line. Every financial event
    (customer payment, platform commission, vendor payout owed,
    delivery fee owed, refund) is its own row rather than being
    inferred from Order fields — so "how much does the platform owe
    vendor X" is a query, not a guess.
    """
    __tablename__ = "ledger_entries"

    id = Column(String, primary_key=True, default=gen_id)
    order_id = Column(String, ForeignKey("orders.id"), nullable=False, index=True)
    transaction_id = Column(String, ForeignKey("payment_transactions.id"), nullable=True)
    hotel_id = Column(String, ForeignKey("hotels.id"), nullable=True, index=True)

    entry_type = Column(Enum(LedgerEntryType), nullable=False, index=True)
    amount = Column(MONEY, nullable=False)  # always positive; entry_type gives direction
    description = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    order = relationship("Order", back_populates="ledger_entries")

    __table_args__ = (
        CheckConstraint("amount >= 0", name="ck_ledger_amount_nonneg"),
    )


class Review(Base):
    __tablename__ = "reviews"

    id = Column(String, primary_key=True, default=gen_id)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    hotel_id = Column(String, ForeignKey("hotels.id"), nullable=False, index=True)
    # NOT NULL + unique: a review must be tied to exactly one order, and
    # an order can be reviewed at most once. This is what actually
    # prevents duplicate/fake reviews at the database level.
    order_id = Column(String, ForeignKey("orders.id"), nullable=False, unique=True)

    rating = Column(Integer, nullable=False)
    comment = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    user = relationship("User", back_populates="reviews")
    hotel = relationship("Hotel", back_populates="reviews")

    __table_args__ = (
        CheckConstraint("rating >= 1 AND rating <= 5", name="ck_reviews_rating_range"),
    )


class AuditLog(Base):
    """
    Append-only record of sensitive administrative/business actions:
    vendor approval/suspension/rejection, menu price changes on an
    existing item, order status overrides, etc.
    """
    __tablename__ = "audit_logs"

    id = Column(String, primary_key=True, default=gen_id)
    actor_user_id = Column(String, ForeignKey("users.id"), nullable=True, index=True)
    action = Column(String, nullable=False, index=True)   # e.g. "hotel.approve", "menu_item.price_change"
    target_type = Column(String, nullable=True)            # e.g. "hotel", "order"
    target_id = Column(String, nullable=True, index=True)
    detail = Column(Text, nullable=True)                    # short human-readable / JSON detail, no secrets
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
