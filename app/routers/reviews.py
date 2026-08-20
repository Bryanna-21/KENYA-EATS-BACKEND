from typing import List

from fastapi import APIRouter, Depends, HTTPException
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
    hotel = db.query(models.Hotel).filter(models.Hotel.id == payload.hotel_id).first()
    if not hotel:
        raise HTTPException(status_code=404, detail="Hotel not found")

    review = models.Review(
        user_id=current_user.id,
        hotel_id=payload.hotel_id,
        order_id=payload.order_id,
        rating=payload.rating,
        comment=payload.comment,
    )
    db.add(review)

    # Recompute running average rating for the hotel.
    new_count = hotel.rating_count + 1
    hotel.rating_avg = ((hotel.rating_avg * hotel.rating_count) + payload.rating) / new_count
    hotel.rating_count = new_count

    db.commit()
    db.refresh(review)
    return review


@router.get("/hotels/{hotel_id}/reviews", response_model=List[schemas.ReviewOut])
def list_reviews(hotel_id: str, db: Session = Depends(get_db)):
    return db.query(models.Review).filter(models.Review.hotel_id == hotel_id).all()
