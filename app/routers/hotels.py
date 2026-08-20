from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from .. import models, schemas
from ..auth import get_current_user, require_role
from ..database import get_db

router = APIRouter(prefix="/hotels", tags=["hotels"])


@router.get("", response_model=List[schemas.HotelOut])
def list_hotels(
    town: Optional[str] = None,
    cuisine_type: Optional[str] = None,
    search: Optional[str] = None,
    open_now: Optional[bool] = None,
    limit: int = Query(50, le=200),
    offset: int = 0,
    db: Session = Depends(get_db),
):
    """
    Public endpoint — browse every approved vendor on the platform.
    Supports filtering so the app stays usable even with thousands
    of hotels: by town, cuisine, free-text search, and open-now.
    """
    q = db.query(models.Hotel).filter(models.Hotel.is_approved == True)  # noqa: E712
    if town:
        q = q.filter(models.Hotel.town.ilike(f"%{town}%"))
    if cuisine_type:
        q = q.filter(models.Hotel.cuisine_type.ilike(f"%{cuisine_type}%"))
    if search:
        q = q.filter(models.Hotel.name.ilike(f"%{search}%"))
    if open_now is not None:
        q = q.filter(models.Hotel.is_open == open_now)

    return q.order_by(models.Hotel.rating_avg.desc()).offset(offset).limit(limit).all()


@router.get("/{hotel_id}", response_model=schemas.HotelOut)
def get_hotel(hotel_id: str, db: Session = Depends(get_db)):
    hotel = db.query(models.Hotel).filter(models.Hotel.id == hotel_id).first()
    if not hotel:
        raise HTTPException(status_code=404, detail="Hotel not found")
    return hotel


@router.post("", response_model=schemas.HotelOut, status_code=201)
def create_hotel(
    payload: schemas.HotelCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role(models.UserRole.vendor, models.UserRole.admin)),
):
    """
    Onboard a new hotel/restaurant. Vendors can register as many
    outlets as they run; each is approved by an admin before it goes
    live for customers (is_approved defaults to False).
    """
    hotel = models.Hotel(owner_id=current_user.id, **payload.model_dump())
    # Admin-created hotels can go live immediately; vendor-created ones need review.
    hotel.is_approved = current_user.role == models.UserRole.admin
    db.add(hotel)
    db.commit()
    db.refresh(hotel)
    return hotel


@router.patch("/{hotel_id}", response_model=schemas.HotelOut)
def update_hotel(
    hotel_id: str,
    payload: schemas.HotelUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    hotel = db.query(models.Hotel).filter(models.Hotel.id == hotel_id).first()
    if not hotel:
        raise HTTPException(status_code=404, detail="Hotel not found")

    is_owner = hotel.owner_id == current_user.id
    is_admin = current_user.role == models.UserRole.admin
    if not (is_owner or is_admin):
        raise HTTPException(status_code=403, detail="Not authorized to edit this hotel")

    data = payload.model_dump(exclude_unset=True)
    if "is_approved" in data and not is_admin:
        raise HTTPException(status_code=403, detail="Only admins can approve hotels")

    for field, value in data.items():
        setattr(hotel, field, value)

    db.commit()
    db.refresh(hotel)
    return hotel


@router.delete("/{hotel_id}", status_code=204)
def delete_hotel(
    hotel_id: str,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    hotel = db.query(models.Hotel).filter(models.Hotel.id == hotel_id).first()
    if not hotel:
        raise HTTPException(status_code=404, detail="Hotel not found")
    if hotel.owner_id != current_user.id and current_user.role != models.UserRole.admin:
        raise HTTPException(status_code=403, detail="Not authorized to delete this hotel")
    db.delete(hotel)
    db.commit()
    return None


@router.get("/mine/list", response_model=List[schemas.HotelOut])
def my_hotels(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role(models.UserRole.vendor)),
):
    return db.query(models.Hotel).filter(models.Hotel.owner_id == current_user.id).all()
