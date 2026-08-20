from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, EmailStr, Field

from .models import UserRole, OrderStatus, PaymentStatus, PaymentMethod


# ---------- Auth / Users ----------

class UserCreate(BaseModel):
    name: str
    email: EmailStr
    phone: Optional[str] = None
    password: str = Field(min_length=6)
    role: UserRole = UserRole.customer


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    id: str
    name: str
    email: str
    phone: Optional[str] = None
    role: UserRole
    default_address: Optional[str] = None

    class Config:
        from_attributes = True


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ---------- Hotels (vendors) ----------

class HotelCreate(BaseModel):
    name: str
    description: Optional[str] = None
    cuisine_type: Optional[str] = None
    town: Optional[str] = None
    address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    phone: Optional[str] = None
    image_url: Optional[str] = None
    opening_time: str = "08:00"
    closing_time: str = "22:00"
    delivery_fee: float = 100.0
    min_order_amount: float = 0.0


class HotelUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    cuisine_type: Optional[str] = None
    town: Optional[str] = None
    address: Optional[str] = None
    phone: Optional[str] = None
    image_url: Optional[str] = None
    opening_time: Optional[str] = None
    closing_time: Optional[str] = None
    is_open: Optional[bool] = None
    is_approved: Optional[bool] = None
    delivery_fee: Optional[float] = None
    min_order_amount: Optional[float] = None


class HotelOut(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    cuisine_type: Optional[str] = None
    town: Optional[str] = None
    address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    phone: Optional[str] = None
    image_url: Optional[str] = None
    opening_time: str
    closing_time: str
    is_open: bool
    is_approved: bool
    delivery_fee: float
    min_order_amount: float
    rating_avg: float
    rating_count: int

    class Config:
        from_attributes = True


# ---------- Menu items ----------

class MenuItemCreate(BaseModel):
    name: str
    description: Optional[str] = None
    category: Optional[str] = None
    price: float
    image_url: Optional[str] = None
    is_vegetarian: bool = False
    spice_level: int = 0
    calories: Optional[int] = None


class MenuItemUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    price: Optional[float] = None
    image_url: Optional[str] = None
    is_available: Optional[bool] = None
    is_vegetarian: Optional[bool] = None
    spice_level: Optional[int] = None
    calories: Optional[int] = None


class MenuItemOut(BaseModel):
    id: str
    hotel_id: str
    name: str
    description: Optional[str] = None
    category: Optional[str] = None
    price: float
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
    quantity: int = Field(gt=0)


class OrderCreate(BaseModel):
    hotel_id: str
    items: List[OrderItemCreate]
    delivery_address: str
    delivery_lat: Optional[float] = None
    delivery_lng: Optional[float] = None
    payment_method: PaymentMethod = PaymentMethod.mpesa
    special_instructions: Optional[str] = None
    mpesa_phone: Optional[str] = None  # required if payment_method == mpesa


class OrderItemOut(BaseModel):
    id: str
    menu_item_id: str
    name_snapshot: str
    price_snapshot: float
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
    delivery_fee: float
    subtotal: float
    total_amount: float
    special_instructions: Optional[str] = None
    created_at: datetime
    items: List[OrderItemOut] = []

    class Config:
        from_attributes = True


class OrderStatusUpdate(BaseModel):
    status: OrderStatus


# ---------- Reviews ----------

class ReviewCreate(BaseModel):
    hotel_id: str
    order_id: Optional[str] = None
    rating: int = Field(ge=1, le=5)
    comment: Optional[str] = None


class ReviewOut(BaseModel):
    id: str
    user_id: str
    hotel_id: str
    rating: int
    comment: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


# ---------- AI ----------

class AIChatRequest(BaseModel):
    message: str
    town: Optional[str] = None
    max_budget: Optional[float] = None


class AIChatSuggestion(BaseModel):
    hotel_id: str
    hotel_name: str
    menu_item_id: str
    item_name: str
    price: float
    reason: str


class AIChatResponse(BaseModel):
    reply: str
    suggestions: List[AIChatSuggestion] = []


class AIRecommendationOut(BaseModel):
    hotel_id: str
    hotel_name: str
    menu_item_id: str
    item_name: str
    price: float
    score: float
    reason: str
