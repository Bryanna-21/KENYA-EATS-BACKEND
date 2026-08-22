from datetime import datetime
from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, EmailStr, Field, field_validator

from .models import UserRole, OrderStatus, PaymentStatus, PaymentMethod, VendorStatus
from .mpesa import normalize_kenyan_phone, InvalidPhoneNumberError


def _validate_phone(v: Optional[str]) -> Optional[str]:
    if v is None or v == "":
        return v
    try:
        return normalize_kenyan_phone(v)
    except InvalidPhoneNumberError as e:
        raise ValueError(str(e))


# ---------- Auth / Users ----------

class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    phone: Optional[str] = None
    password: str = Field(min_length=8, max_length=128)
    role: UserRole = UserRole.customer

    _validate_phone = field_validator("phone")(_validate_phone)

    @field_validator("role")
    @classmethod
    def no_self_service_admin(cls, v):
        if v == UserRole.admin:
            raise ValueError("Admin accounts cannot be created via public registration")
        return v


class UserLogin(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    id: str
    name: str
    email: str
    phone: Optional[str] = None
    role: UserRole
    default_address: Optional[str] = None

    class Config:
        from_attributes = True


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserOut


class AccessToken(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


# ---------- Hotels (vendors) ----------

class HotelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: Optional[str] = Field(default=None, max_length=2000)
    cuisine_type: Optional[str] = Field(default=None, max_length=80)
    town: Optional[str] = Field(default=None, max_length=80)
    address: Optional[str] = Field(default=None, max_length=300)
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lng: Optional[float] = Field(default=None, ge=-180, le=180)
    phone: Optional[str] = None
    image_url: Optional[str] = Field(default=None, max_length=500)
    opening_time: str = Field(default="08:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    closing_time: str = Field(default="22:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    delivery_fee: Decimal = Field(default=Decimal("100"), ge=0, le=100000)
    min_order_amount: Decimal = Field(default=Decimal("0"), ge=0, le=1000000)

    _validate_phone = field_validator("phone")(_validate_phone)


class HotelUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=160)
    description: Optional[str] = Field(default=None, max_length=2000)
    cuisine_type: Optional[str] = Field(default=None, max_length=80)
    town: Optional[str] = Field(default=None, max_length=80)
    address: Optional[str] = Field(default=None, max_length=300)
    phone: Optional[str] = None
    image_url: Optional[str] = Field(default=None, max_length=500)
    opening_time: Optional[str] = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    closing_time: Optional[str] = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    is_open: Optional[bool] = None
    delivery_fee: Optional[Decimal] = Field(default=None, ge=0, le=100000)
    min_order_amount: Optional[Decimal] = Field(default=None, ge=0, le=1000000)

    _validate_phone = field_validator("phone")(_validate_phone)


class VendorStatusUpdate(BaseModel):
    status: VendorStatus
    reason: Optional[str] = Field(default=None, max_length=500)


class HotelOut(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    cuisine_type: Optional[str] = None
    town: Optional[str] = None
    address: Optional[str] = None
    lat: Optional[Decimal] = None
    lng: Optional[Decimal] = None
    phone: Optional[str] = None
    image_url: Optional[str] = None
    opening_time: str
    closing_time: str
    is_open: bool
    status: VendorStatus
    is_approved: bool  # derived convenience field, kept for existing frontend compatibility
    delivery_fee: Decimal
    min_order_amount: Decimal
    rating_avg: Decimal
    rating_count: int

    class Config:
        from_attributes = True


# ---------- Menu items ----------

class MenuItemCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: Optional[str] = Field(default=None, max_length=1000)
    category: Optional[str] = Field(default=None, max_length=60)
    price: Decimal = Field(gt=0, le=1000000)
    image_url: Optional[str] = Field(default=None, max_length=500)
    is_vegetarian: bool = False
    spice_level: int = Field(default=0, ge=0, le=3)
    calories: Optional[int] = Field(default=None, ge=0, le=20000)


class MenuItemUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=160)
    description: Optional[str] = Field(default=None, max_length=1000)
    category: Optional[str] = Field(default=None, max_length=60)
    price: Optional[Decimal] = Field(default=None, gt=0, le=1000000)
    image_url: Optional[str] = Field(default=None, max_length=500)
    is_available: Optional[bool] = None
    is_vegetarian: Optional[bool] = None
    spice_level: Optional[int] = Field(default=None, ge=0, le=3)
    calories: Optional[int] = Field(default=None, ge=0, le=20000)


class MenuItemOut(BaseModel):
    id: str
    hotel_id: str
    name: str
    description: Optional[str] = None
    category: Optional[str] = None
    price: Decimal
    image_url: Optional[str] = None
    is_available: bool
    is_vegetarian: bool
    spice_level: int
    calories: Optional[int] = None
    times_ordered: int

    class Config:
        from_attributes = True


# ---------- Orders ----------

class OrderItemCreate(BaseModel):
    menu_item_id: str
    quantity: int = Field(gt=0, le=50)


class OrderCreate(BaseModel):
    hotel_id: str
    items: List[OrderItemCreate] = Field(min_length=1, max_length=50)
    delivery_address: str = Field(min_length=3, max_length=400)
    delivery_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    delivery_lng: Optional[float] = Field(default=None, ge=-180, le=180)
    payment_method: PaymentMethod = PaymentMethod.mpesa
    special_instructions: Optional[str] = Field(default=None, max_length=500)
    mpesa_phone: Optional[str] = None

    _validate_phone = field_validator("mpesa_phone")(_validate_phone)


class OrderItemOut(BaseModel):
    id: str
    menu_item_id: str
    name_snapshot: str
    price_snapshot: Decimal
    quantity: int

    class Config:
        from_attributes = True


class OrderOut(BaseModel):
    id: str
    customer_id: str
    hotel_id: str
    rider_id: Optional[str] = None
    status: OrderStatus
    payment_method: PaymentMethod
    payment_status: PaymentStatus
    delivery_address: str
    delivery_fee: Decimal
    subtotal: Decimal
    total_amount: Decimal
    special_instructions: Optional[str] = None
    created_at: datetime
    items: List[OrderItemOut] = []

    class Config:
        from_attributes = True


class OrderStatusUpdate(BaseModel):
    status: OrderStatus
    reason: Optional[str] = Field(default=None, max_length=500)


class RiderAssign(BaseModel):
    rider_id: str


class PaginatedParams(BaseModel):
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0, le=100000)


# ---------- Reviews ----------

class ReviewCreate(BaseModel):
    order_id: str
    rating: int = Field(ge=1, le=5)
    comment: Optional[str] = Field(default=None, max_length=1000)


class ReviewOut(BaseModel):
    id: str
    user_id: str
    hotel_id: str
    order_id: str
    rating: int
    comment: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


# ---------- AI ----------

class AIChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=400)
    town: Optional[str] = Field(default=None, max_length=80)
    max_budget: Optional[Decimal] = Field(default=None, ge=0, le=1000000)


class AIChatSuggestion(BaseModel):
    hotel_id: str
    hotel_name: str
    menu_item_id: str
    item_name: str
    price: Decimal
    reason: str


class AIChatResponse(BaseModel):
    reply: str
    suggestions: List[AIChatSuggestion] = []


class AIRecommendationOut(BaseModel):
    hotel_id: str
    hotel_name: str
    menu_item_id: str
    item_name: str
    price: Decimal
    score: float
    reason: str
