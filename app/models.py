import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean, Column, DateTime, Enum, Float, ForeignKey, Integer, String, Text
)
from sqlalchemy.orm import relationship

from .database import Base


def gen_id():
    return str(uuid.uuid4())


class UserRole(str, enum.Enum):
    customer = "customer"
    vendor = "vendor"       # owns/manages one or more hotels
    rider = "rider"         # delivery rider
    admin = "admin"         # platform admin


class OrderStatus(str, enum.Enum):
    pending = "pending"                 # placed, awaiting vendor confirmation
    confirmed = "confirmed"             # vendor accepted
    preparing = "preparing"
    ready_for_pickup = "ready_for_pickup"
    out_for_delivery = "out_for_delivery"
    delivered = "delivered"
    cancelled = "cancelled"


class PaymentStatus(str, enum.Enum):
    unpaid = "unpaid"
    pending = "pending"     # e.g. M-Pesa STK push sent, awaiting confirmation
    paid = "paid"
    failed = "failed"
    refunded = "refunded"


class PaymentMethod(str, enum.Enum):
    mpesa = "mpesa"
    cash_on_delivery = "cash_on_delivery"
    card = "card"


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=gen_id)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    phone = Column(String, unique=True, index=True, nullable=True)
    hashed_password = Column(String, nullable=False)
    role = Column(Enum(UserRole), default=UserRole.customer, nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    # Delivery defaults for customers
    default_address = Column(String, nullable=True)
    default_lat = Column(Float, nullable=True)
    default_lng = Column(Float, nullable=True)

    hotels = relationship("Hotel", back_populates="owner")
    orders = relationship("Order", back_populates="customer", foreign_keys="Order.customer_id")
    reviews = relationship("Review", back_populates="user")


class Hotel(Base):
    """
    A vendor on the platform: a restaurant, hotel kitchen, cafe, cloud
    kitchen, etc. The platform is designed to host an unbounded number
    of these — nothing in the schema or API caps vendor count.
    """
    __tablename__ = "hotels"

    id = Column(String, primary_key=True, default=gen_id)
    owner_id = Column(String, ForeignKey("users.id"), nullable=True)

    name = Column(String, nullable=False, index=True)
    description = Column(Text, nullable=True)
    cuisine_type = Column(String, nullable=True, index=True)  # e.g. "Swahili", "Nyama Choma", "Fast Food"
    town = Column(String, nullable=True, index=True)          # e.g. "Nairobi", "Kisumu", "Mombasa"
    address = Column(String, nullable=True)
    lat = Column(Float, nullable=True)
    lng = Column(Float, nullable=True)
    phone = Column(String, nullable=True)
    image_url = Column(String, nullable=True)

    opening_time = Column(String, default="08:00")   # "HH:MM"
    closing_time = Column(String, default="22:00")
    is_open = Column(Boolean, default=True)           # manual override switch
    is_approved = Column(Boolean, default=False)       # admin must approve new vendors
    avg_prep_minutes = Column(Integer, default=25)
    delivery_fee = Column(Float, default=100.0)        # KES flat fee, can be overridden by delivery logic
    min_order_amount = Column(Float, default=0.0)

    rating_avg = Column(Float, default=0.0)
    rating_count = Column(Integer, default=0)

    created_at = Column(DateTime, default=datetime.utcnow)

    owner = relationship("User", back_populates="hotels")
    menu_items = relationship("MenuItem", back_populates="hotel", cascade="all, delete-orphan")
    orders = relationship("Order", back_populates="hotel")
    reviews = relationship("Review", back_populates="hotel")


class MenuItem(Base):
    __tablename__ = "menu_items"

    id = Column(String, primary_key=True, default=gen_id)
    hotel_id = Column(String, ForeignKey("hotels.id"), nullable=False)

    name = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    category = Column(String, nullable=True, index=True)  # e.g. "Breakfast", "Main", "Drinks"
    price = Column(Float, nullable=False)                 # KES
    image_url = Column(String, nullable=True)

    is_available = Column(Boolean, default=True)
    is_vegetarian = Column(Boolean, default=False)
    spice_level = Column(Integer, default=0)               # 0-3
    calories = Column(Integer, nullable=True)

    times_ordered = Column(Integer, default=0)             # cached popularity counter, used by the recommender

    hotel = relationship("Hotel", back_populates="menu_items")


class Order(Base):
    __tablename__ = "orders"

    id = Column(String, primary_key=True, default=gen_id)
    customer_id = Column(String, ForeignKey("users.id"), nullable=False)
    hotel_id = Column(String, ForeignKey("hotels.id"), nullable=False)
    rider_id = Column(String, ForeignKey("users.id"), nullable=True)

    status = Column(Enum(OrderStatus), default=OrderStatus.pending)
    payment_method = Column(Enum(PaymentMethod), default=PaymentMethod.mpesa)
    payment_status = Column(Enum(PaymentStatus), default=PaymentStatus.unpaid)
    mpesa_checkout_request_id = Column(String, nullable=True)

    delivery_address = Column(String, nullable=False)
    delivery_lat = Column(Float, nullable=True)
    delivery_lng = Column(Float, nullable=True)
    delivery_fee = Column(Float, default=0.0)

    subtotal = Column(Float, default=0.0)
    total_amount = Column(Float, default=0.0)

    special_instructions = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    customer = relationship("User", back_populates="orders", foreign_keys=[customer_id])
    hotel = relationship("Hotel", back_populates="orders")
    items = relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")


class OrderItem(Base):
    __tablename__ = "order_items"

    id = Column(String, primary_key=True, default=gen_id)
    order_id = Column(String, ForeignKey("orders.id"), nullable=False)
    menu_item_id = Column(String, ForeignKey("menu_items.id"), nullable=False)

    name_snapshot = Column(String, nullable=False)   # in case menu item name changes later
    price_snapshot = Column(Float, nullable=False)
    quantity = Column(Integer, default=1)

    order = relationship("Order", back_populates="items")
    menu_item = relationship("MenuItem")


class Review(Base):
    __tablename__ = "reviews"

    id = Column(String, primary_key=True, default=gen_id)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    hotel_id = Column(String, ForeignKey("hotels.id"), nullable=False)
    order_id = Column(String, ForeignKey("orders.id"), nullable=True)

    rating = Column(Integer, nullable=False)  # 1-5
    comment = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="reviews")
    hotel = relationship("Hotel", back_populates="reviews")
