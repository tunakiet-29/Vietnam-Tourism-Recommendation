from sqlalchemy.orm import Session

from app.models.recommendation_setting import RecommendationSetting
from app.services.recommendation_service import (
    recommend_fpgrowth,
    recommend_fpgrowth_fallback,
)


DEFAULT_RECOMMENDATION_METHOD = "euclidean"
RECOMMENDATION_METHOD_LABELS = {
    "euclidean": "FP-Growth: Euclidean nearest patterns",
    "fallback": "FP-Growth: full-history matching with fallback",
}


def get_recommendation_method(db: Session) -> str:
    setting = db.get(RecommendationSetting, 1)
    if setting is None:
        return DEFAULT_RECOMMENDATION_METHOD
    return setting.method


def set_recommendation_method(
    db: Session,
    method: str,
) -> RecommendationSetting:
    if method not in RECOMMENDATION_METHOD_LABELS:
        raise ValueError(f"Unsupported recommendation method: {method}")

    setting = db.get(RecommendationSetting, 1)
    if setting is None:
        setting = RecommendationSetting(id=1, method=method)
        db.add(setting)
    else:
        setting.method = method

    db.commit()
    db.refresh(setting)
    return setting


def serialize_recommendation_method(method: str) -> dict[str, str]:
    try:
        label = RECOMMENDATION_METHOD_LABELS[method]
    except KeyError as exc:
        raise ValueError(
            f"Unsupported recommendation method in database: {method}"
        ) from exc

    return {"method": method, "label": label}


def recommend_with_active_method(
    db: Session,
    history: list[str],
    top_k: int,
) -> dict:
    method = get_recommendation_method(db)
    if method == "euclidean":
        result = recommend_fpgrowth(history, top_k)
    elif method == "fallback":
        result = recommend_fpgrowth_fallback(history, top_k)
    else:
        raise ValueError(
            f"Unsupported recommendation method in database: {method}"
        )

    result["algorithm"] = RECOMMENDATION_METHOD_LABELS[method]
    return result
