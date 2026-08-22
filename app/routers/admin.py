from typing import List

from fastapi import APIRouter, Depends, Query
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
    approved_hotels = db.query(func.count(models.Hotel.id)).filter(
        models.Hotel.status == models.VendorStatus.approved
    ).scalar()
    pending_hotels = db.query(func.count(models.Hotel.id)).filter(
        models.Hotel.status == models.VendorStatus.pending_approval
    ).scalar()
    total_orders = db.query(func.count(models.Order.id)).scalar()
    total_users = db.query(func.count(models.User.id)).scalar()
    gmv = db.query(func.coalesce(func.sum(models.Order.total_amount), 0)).filter(
        models.Order.payment_status == models.PaymentStatus.paid
    ).scalar()
    platform_commission = db.query(func.coalesce(func.sum(models.LedgerEntry.amount), 0)).filter(
        models.LedgerEntry.entry_type == models.LedgerEntryType.platform_commission
    ).scalar()
    towns = [t[0] for t in db.query(models.Hotel.town).distinct().all() if t[0]]

    return {
        "total_hotels": total_hotels,
        "approved_hotels": approved_hotels,
        "pending_hotels": pending_hotels,
        "total_orders": total_orders,
        "total_users": total_users,
        "gross_merchandise_value_kes": str(gmv),
        "platform_commission_kes": str(platform_commission),
        "towns_covered": towns,
    }


@router.get("/hotels/pending", response_model=List[schemas.HotelOut])
def pending_hotels(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_admin),
):
    return db.query(models.Hotel).filter(
        models.Hotel.status == models.VendorStatus.pending_approval
    ).all()


@router.get("/users", response_model=List[schemas.UserOut])
def list_users(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_admin),
):
    return db.query(models.User).offset(offset).limit(limit).all()


@router.get("/hotels/{hotel_id}/ledger")
def hotel_ledger(
    hotel_id: str,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_admin),
):
    """What the platform owes/has paid a given vendor, derived from
    ledger entries rather than guessed from order status."""
    rows = (
        db.query(models.LedgerEntry.entry_type, func.sum(models.LedgerEntry.amount))
        .filter(models.LedgerEntry.hotel_id == hotel_id)
        .group_by(models.LedgerEntry.entry_type)
        .all()
    )
    return {entry_type.value: str(total) for entry_type, total in rows}


@router.get("/audit-logs")
def audit_logs(
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_admin),
):
    logs = (
        db.query(models.AuditLog)
        .order_by(models.AuditLog.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": l.id, "actor_user_id": l.actor_user_id, "action": l.action,
            "target_type": l.target_type, "target_id": l.target_id,
            "detail": l.detail, "created_at": l.created_at.isoformat(),
        }
        for l in logs
    ]
