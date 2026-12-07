from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_admin
from app.models.user import User
from app.schemas.recommendation_setting import (
    RecommendationMethodResponse,
    RecommendationMethodUpdate,
)
from app.services.ml_destination_recommendation_service import (
    MLModelUnavailableError,
)
from app.services.recommendation_settings_service import (
    get_recommendation_method,
    serialize_recommendation_method,
    set_recommendation_method,
)


router = APIRouter(
    prefix="/api/v1/admin/recommendation-settings",
    tags=["Admin Recommendation Settings"],
)


@router.get(
    "/method",
    response_model=RecommendationMethodResponse,
)
def get_method(
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> dict[str, str | bool]:
    return serialize_recommendation_method(
        get_recommendation_method(db)
    )


@router.put(
    "/method",
    response_model=RecommendationMethodResponse,
)
def update_method(
    request: RecommendationMethodUpdate,
    _: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> dict[str, str | bool]:
    try:
        setting = set_recommendation_method(db, request.method)
    except MLModelUnavailableError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc
    return serialize_recommendation_method(setting.method)
