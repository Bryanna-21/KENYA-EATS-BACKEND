from typing import List

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models, schemas
from ..auth import require_role
from ..database import get_db

router = APIRouter(prefix="/admin", tags=["admin"])

require_admin = require_role(models.UserRole.admin)


@router.get("/stats")
def platform_stats(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_admin),
):
    total_hotels = db.query(func.count(models.Hotel.id)).scalar()
    approved_hotels = db.query(func.count(models.Hotel.id)).filter(models.Hotel.is_approved == True).scalar()  # noqa: E712
    pending_hotels = total_hotels - approved_hotels
    total_orders = db.query(func.count(models.Order.id)).scalar()
    total_users = db.query(func.count(models.User.id)).scalar()
    gmv = db.query(func.coalesce(func.sum(models.Order.total_amount), 0.0)).filter(
        models.Order.payment_status == models.PaymentStatus.paid
    ).scalar()
    towns = [t[0] for t in db.query(models.Hotel.town).distinct().all() if t[0]]

    return {
        "total_hotels": total_hotels,
        "approved_hotels": approved_hotels,
        "pending_hotels": pending_hotels,
        "total_orders": total_orders,
        "total_users": total_users,
        "gross_merchandise_value_kes": gmv,
        "towns_covered": towns,
    }


@router.get("/hotels/pending", response_model=List[schemas.HotelOut])
def pending_hotels(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_admin),
):
    return db.query(models.Hotel).filter(models.Hotel.is_approved == False).all()  # noqa: E712


@router.get("/users", response_model=List[schemas.UserOut])
def list_users(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_admin),
):
    return db.query(models.User).all()
