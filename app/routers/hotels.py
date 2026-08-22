from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from .. import models, schemas, audit
from ..auth import get_current_user, require_role
from ..database import get_db

router = APIRouter(prefix="/hotels", tags=["hotels"])


@router.get("", response_model=List[schemas.HotelOut])
def list_hotels(
    town: Optional[str] = Query(default=None, max_length=80),
    cuisine_type: Optional[str] = Query(default=None, max_length=80),
    search: Optional[str] = Query(default=None, max_length=120),
    open_now: Optional[bool] = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=100000),
    db: Session = Depends(get_db),
):
    """Public endpoint -- only APPROVED vendors are visible here."""
    q = db.query(models.Hotel).filter(models.Hotel.status == models.VendorStatus.approved)
    if town:
        q = q.filter(models.Hotel.town.ilike(f"%{town}%"))
    if cuisine_type:
        q = q.filter(models.Hotel.cuisine_type.ilike(f"%{cuisine_type}%"))
    if search:
        q = q.filter(models.Hotel.name.ilike(f"%{search}%"))
    if open_now is not None:
        q = q.filter(models.Hotel.is_open == open_now)

    return q.order_by(models.Hotel.rating_avg.desc()).offset(offset).limit(limit).all()


@router.get("/mine/list", response_model=List[schemas.HotelOut])
def my_hotels(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role(models.UserRole.vendor)),
):
    """A vendor's own hotels, regardless of approval status -- this is
    what lets a vendor see a hotel they just registered before an
    admin has approved it."""
    return db.query(models.Hotel).filter(models.Hotel.owner_id == current_user.id).all()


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
    hotel = models.Hotel(owner_id=current_user.id, **payload.model_dump())
    # Admin-created hotels can go live immediately; vendor-created ones
    # start pending and require explicit admin approval.
    hotel.status = (
        models.VendorStatus.approved if current_user.role == models.UserRole.admin
        else models.VendorStatus.pending_approval
    )
    db.add(hotel)
    audit.record(db, current_user.id, "hotel.create", "hotel", None, detail=hotel.name)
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
        # Deliberately identical 404 message as "not found" would leak
        # existence -- but here the hotel IS publicly listable via
        # GET, so 403 with no extra detail is fine and standard.
        raise HTTPException(status_code=403, detail="Not authorized to edit this hotel")

    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        setattr(hotel, field, value)

    audit.record(db, current_user.id, "hotel.update", "hotel", hotel.id, detail=str(list(data.keys())))
    db.commit()
    db.refresh(hotel)
    return hotel


@router.post("/{hotel_id}/status", response_model=schemas.HotelOut)
def set_vendor_status(
    hotel_id: str,
    payload: schemas.VendorStatusUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_role(models.UserRole.admin)),
):
    """Admin-only: approve / suspend / reject a vendor. Separated from
    the general PATCH endpoint so approval can never be granted as a
    side effect of an unrelated field update, and so every approval
    decision is individually audit-logged with its reason."""
    hotel = db.query(models.Hotel).filter(models.Hotel.id == hotel_id).first()
    if not hotel:
        raise HTTPException(status_code=404, detail="Hotel not found")

    previous = hotel.status
    hotel.status = payload.status
    audit.record(
        db, current_user.id, f"hotel.status.{payload.status.value}", "hotel", hotel.id,
        detail=f"{previous.value} -> {payload.status.value}" + (f" ({payload.reason})" if payload.reason else ""),
    )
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
    audit.record(db, current_user.id, "hotel.delete", "hotel", hotel.id, detail=hotel.name)
    db.delete(hotel)
    db.commit()
    return None
