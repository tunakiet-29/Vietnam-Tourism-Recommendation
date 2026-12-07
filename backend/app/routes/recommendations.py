from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.recommendation import (
    RecommendationRequest,
    RecommendationResponse,
)
from app.services.recommendation_settings_service import (
    recommend_with_active_method,
)
from app.services.ml_destination_recommendation_service import (
    MLModelUnavailableError,
)


router = APIRouter(
    prefix="/recommend",
    tags=["Recommendations"],
)


@router.post("", response_model=RecommendationResponse)
def recommend(
    request: RecommendationRequest,
    db: Session = Depends(get_db),
) -> RecommendationResponse:
    try:
        result = recommend_with_active_method(
            db,
            request.history,
            request.top_k,
            ml_features=(
                request.ml_features.model_dump()
                if request.ml_features is not None
                else None
            ),
        )

    except MLModelUnavailableError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Recommendation failed: {exc}",
        ) from exc

    return RecommendationResponse(
        **result,
    )