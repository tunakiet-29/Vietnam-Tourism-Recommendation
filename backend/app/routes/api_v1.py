from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.schemas.recommendation import (
    RecommendationRequest,
    RecommendationResponse,
)
from app.services.destination_service import get_destinations
from app.services.recommendation_service import (
    get_model_info,
)
from app.services.recommendation_settings_service import (
    get_recommendation_method,
    recommend_with_active_method,
    serialize_recommendation_method,
)
from app.services.ml_destination_recommendation_service import (
    MLModelUnavailableError,
)
from app.services.travel_history_service import get_user_travel_history

router = APIRouter(
    prefix="/api/v1",
    tags=["API v1"],
)


@router.get("/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "algorithm": "FP-Growth",
    }


@router.get("/model-info")
def model_info(
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    result = get_model_info()
    result["recommendation_method"] = serialize_recommendation_method(
        get_recommendation_method(db)
    )
    return result


@router.get("/destinations")
def list_destinations(
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    destinations = get_destinations(db)

    return {
        "status": "SUCCESS",
        "count": len(destinations),
        "destinations": destinations,
    }


@router.post(
    "/recommendations",
    response_model=RecommendationResponse,
)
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

@router.get(
    "/recommendations/me",
    response_model=RecommendationResponse,
)
def recommend_for_current_user(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecommendationResponse:
    history = get_user_travel_history(
        db,
        current_user.id,
    )

    try:
        result = recommend_with_active_method(
            db,
            history,
            5,
            user_id=current_user.id,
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