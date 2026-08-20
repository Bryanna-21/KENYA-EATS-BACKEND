from typing import List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import models, schemas
from ..ai import recommender
from ..auth import get_current_user
from ..database import get_db

router = APIRouter(prefix="/ai", tags=["ai"])


@router.get("/recommendations", response_model=List[schemas.AIRecommendationOut])
def get_recommendations(
    town: Optional[str] = None,
    limit: int = 10,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    """Personalized 'what to eat now' feed, blending popularity,
    hotel rating, and the user's own order history."""
    results = recommender.recommend_for_user(db, current_user, town=town, limit=limit)
    return [
        schemas.AIRecommendationOut(
            hotel_id=r.hotel_id,
            hotel_name=r.hotel_name,
            menu_item_id=r.menu_item_id,
            item_name=r.item_name,
            price=r.price,
            score=r.score,
            reason=r.reason,
        )
        for r in results
    ]


@router.post("/chat", response_model=schemas.AIChatResponse)
def ai_chat(
    payload: schemas.AIChatRequest,
    db: Session = Depends(get_db),
):
    """
    Free-text ordering assistant: 'something spicy under 400 in
    Kilimani' -> filtered, ranked menu suggestions plus a natural
    language reply. Works without any API key; upgrades automatically
    to Claude for the reply text if ANTHROPIC_API_KEY is set.
    """
    result = recommender.chat(db, payload.message, town=payload.town, max_budget=payload.max_budget)
    return schemas.AIChatResponse(
        reply=result["reply"],
        suggestions=[
            schemas.AIChatSuggestion(
                hotel_id=s.hotel_id,
                hotel_name=s.hotel_name,
                menu_item_id=s.menu_item_id,
                item_name=s.item_name,
                price=s.price,
                reason=s.reason,
            )
            for s in result["suggestions"]
        ],
    )
