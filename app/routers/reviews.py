from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import models, schemas
from ..auth import require_role
from ..database import get_db

router = APIRouter(tags=["reviews"])


@router.post("/reviews", response_model=schemas.ReviewOut, status_code=201)
def create_review(
    payload: schemas.ReviewCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role(models.UserRole.customer)),
):
    order = db.query(models.Order).filter(models.Order.id == payload.order_id).first()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    # Eligibility, enforced server-side: this must be the caller's own
    # order, and it must have actually been delivered. Fixed: previously
    # a customer could submit a review for ANY hotel_id with no check
    # that they ever ordered from it, let alone received the order.
    if order.customer_id != current_user.id:
        raise HTTPException(status_code=403, detail="You can only review your own orders")
    if order.status != models.OrderStatus.delivered:
        raise HTTPException(status_code=400, detail="You can only review an order after it has been delivered")

    existing = db.query(models.Review).filter(models.Review.order_id == order.id).first()
    if existing:
        raise HTTPException(status_code=409, detail="This order has already been reviewed")

    hotel = db.query(models.Hotel).filter(models.Hotel.id == order.hotel_id).first()

    review = models.Review(
        user_id=current_user.id,
        hotel_id=order.hotel_id,
        order_id=order.id,
        rating=payload.rating,
        comment=payload.comment,
    )
    db.add(review)

    new_count = hotel.rating_count + 1
    hotel.rating_avg = ((hotel.rating_avg * hotel.rating_count) + payload.rating) / new_count
    hotel.rating_count = new_count

    try:
        db.commit()
    except IntegrityError:
        # Belt-and-braces: the DB-level UNIQUE constraint on
        # reviews.order_id catches a race between two concurrent
        # submissions that both passed the check above.
        db.rollback()
        raise HTTPException(status_code=409, detail="This order has already been reviewed")

    db.refresh(review)
    return review


@router.get("/hotels/{hotel_id}/reviews", response_model=List[schemas.ReviewOut])
def list_reviews(hotel_id: str, db: Session = Depends(get_db)):
    return db.query(models.Review).filter(models.Review.hotel_id == hotel_id).limit(200).all()
