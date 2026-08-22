from typing import List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import models, schemas
from ..ai import recommender
from ..auth import get_current_user
from ..database import get_db
from ..rate_limit import rate_limit

router = APIRouter(prefix="/ai", tags=["ai"])


@router.get(
    "/recommendations", response_model=List[schemas.AIRecommendationOut],
    dependencies=[Depends(rate_limit("ai_recommendations", max_requests=30, window_seconds=60))],
)
def get_recommendations(
    town: Optional[str] = None,
    limit: int = 10,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    limit = max(1, min(limit, 25))
    results = recommender.recommend_for_user(db, current_user, town=town, limit=limit)
    return [
        schemas.AIRecommendationOut(
            hotel_id=r.hotel_id, hotel_name=r.hotel_name, menu_item_id=r.menu_item_id,
            item_name=r.item_name, price=r.price, score=r.score, reason=r.reason,
        )
        for r in results
    ]


@router.post(
    "/chat", response_model=schemas.AIChatResponse,
    dependencies=[Depends(rate_limit("ai_chat", max_requests=15, window_seconds=60))],
)
def ai_chat(payload: schemas.AIChatRequest, db: Session = Depends(get_db)):
    """
    Free-text ordering assistant. Note what this endpoint CANNOT do,
    by construction: it only ever reads the menu catalog and returns
    suggestions. It has no access to order creation, payment, or any
    other mutating operation -- a prompt-injected message can at worst
    return misleading suggestions, never place an order, move money,
    or bypass RBAC, because those actions require a separate
    authenticated call to their own endpoints with their own checks.
    """
    result = recommender.chat(db, payload.message, town=payload.town, max_budget=payload.max_budget)
    return schemas.AIChatResponse(
        reply=result["reply"],
        suggestions=[
            schemas.AIChatSuggestion(
                hotel_id=s.hotel_id, hotel_name=s.hotel_name, menu_item_id=s.menu_item_id,
                item_name=s.item_name, price=s.price, reason=s.reason,
            )
            for s in result["suggestions"]
        ],
    )
