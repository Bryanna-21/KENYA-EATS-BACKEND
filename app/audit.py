"""
Append-only audit trail for sensitive administrative/business actions.
Call record() inside the same DB transaction as the action it
describes (before commit) so the log entry and the change it
describes succeed or fail together.
"""
from sqlalchemy.orm import Session

from . import models


def record(db: Session, actor_user_id, action: str, target_type: str = None,
           target_id: str = None, detail: str = None) -> None:
    entry = models.AuditLog(
        actor_user_id=actor_user_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        detail=detail,
    )
    db.add(entry)
