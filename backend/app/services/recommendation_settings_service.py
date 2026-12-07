from sqlalchemy.orm import Session

from app.models.recommendation_setting import RecommendationSetting
from app.services.ml_destination_recommendation_service import (
    is_model_available,
    load_model_bundle,
    recommend_for_user as recommend_ml_for_user,
    recommend_from_features as recommend_ml_from_features,
    validate_ml_model,
)
from app.services.recommendation_service import (
    recommend_fpgrowth,
    recommend_fpgrowth_fallback,
)


DEFAULT_RECOMMENDATION_METHOD = "euclidean"
RECOMMENDATION_METHOD_LABELS = {
    "euclidean": "FP-Growth: Euclidean nearest patterns",
    "fallback": "FP-Growth: full-history matching with fallback",
    "ml": "Machine Learning: XGB Ranker",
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
    ensure_recommendation_method_available(method)

    setting = db.get(RecommendationSetting, 1)
    if setting is None:
        setting = RecommendationSetting(id=1, method=method)
        db.add(setting)
    else:
        setting.method = method

    db.commit()
    db.refresh(setting)
    return setting


def serialize_recommendation_method(method: str) -> dict[str, str | bool]:
    try:
        label = RECOMMENDATION_METHOD_LABELS[method]
    except KeyError as exc:
        raise ValueError(
            f"Unsupported recommendation method in database: {method}"
        ) from exc

    return {
        "method": method,
        "label": label,
        "available": method != "ml" or is_model_available(),
        "ml_available": is_model_available(),
    }


def ensure_recommendation_method_available(method: str) -> None:
    if method == "ml":
        validate_ml_model()


def recommend_with_active_method(
    db: Session,
    history: list[str],
    top_k: int,
    *,
    user_id: int | None = None,
    ml_features: dict | None = None,
) -> dict:
    method = get_recommendation_method(db)
    if method == "euclidean":
        result = recommend_fpgrowth(history, top_k)
    elif method == "fallback":
        result = recommend_fpgrowth_fallback(history, top_k)
    elif method == "ml":
        if user_id is not None:
            result = recommend_ml_for_user(db, user_id, top_k)
        elif ml_features is not None:
            result = recommend_ml_from_features(
                bundle=load_model_bundle(),
                history=history,
                feature_vectors=ml_features,
                top_k=top_k,
            )
        else:
            raise ValueError(
                "The ML method needs feature vectors. Use the personalized "
                "endpoint or provide ml_features."
            )
    else:
        raise ValueError(
            f"Unsupported recommendation method in database: {method}"
        )

    result["algorithm"] = RECOMMENDATION_METHOD_LABELS[method]
    return result
