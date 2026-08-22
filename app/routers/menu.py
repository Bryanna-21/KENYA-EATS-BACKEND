from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from .. import models, schemas, audit
from ..auth import get_current_user
from ..database import get_db

router = APIRouter(tags=["menu"])


def _assert_owns_hotel(hotel: models.Hotel, user: models.User):
    if hotel.owner_id != user.id and user.role != models.UserRole.admin:
        raise HTTPException(status_code=403, detail="Not authorized for this hotel's menu")


@router.get("/hotels/{hotel_id}/menu", response_model=List[schemas.MenuItemOut])
def list_menu(
    hotel_id: str,
    category: Optional[str] = Query(default=None, max_length=60),
    available_only: bool = True,
    db: Session = Depends(get_db),
):
    q = db.query(models.MenuItem).filter(models.MenuItem.hotel_id == hotel_id)
    if category:
        q = q.filter(models.MenuItem.category.ilike(f"%{category}%"))
    if available_only:
        q = q.filter(models.MenuItem.is_available == True)  # noqa: E712
    return q.all()


@router.post("/hotels/{hotel_id}/menu", response_model=schemas.MenuItemOut, status_code=201)
def add_menu_item(
    hotel_id: str,
    payload: schemas.MenuItemCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    hotel = db.query(models.Hotel).filter(models.Hotel.id == hotel_id).first()
    if not hotel:
        raise HTTPException(status_code=404, detail="Hotel not found")
    _assert_owns_hotel(hotel, current_user)

    item = models.MenuItem(hotel_id=hotel_id, **payload.model_dump())
    db.add(item)
    audit.record(db, current_user.id, "menu_item.create", "menu_item", None, detail=item.name)
    db.commit()
    db.refresh(item)
    return item


@router.patch("/menu/{item_id}", response_model=schemas.MenuItemOut)
def update_menu_item(
    item_id: str,
    payload: schemas.MenuItemUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    item = db.query(models.MenuItem).filter(models.MenuItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Menu item not found")
    _assert_owns_hotel(item.hotel, current_user)

    data = payload.model_dump(exclude_unset=True)
    if "price" in data and data["price"] != item.price:
        audit.record(
            db, current_user.id, "menu_item.price_change", "menu_item", item.id,
            detail=f"{item.price} -> {data['price']}",
        )
    for field, value in data.items():
        setattr(item, field, value)
    db.commit()
    db.refresh(item)
    return item


@router.delete("/menu/{item_id}", status_code=204)
def delete_menu_item(
    item_id: str,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    item = db.query(models.MenuItem).filter(models.MenuItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Menu item not found")
    _assert_owns_hotel(item.hotel, current_user)
    audit.record(db, current_user.id, "menu_item.delete", "menu_item", item.id, detail=item.name)
    db.delete(item)
    db.commit()
    return None
