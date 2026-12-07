from __future__ import annotations

import pickle
from pathlib import Path
from threading import RLock
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.booking import Booking
from app.models.destination import Destination
from app.models.tour import Tour
from app.models.user import User
from app.services.ml_destination_features import (
    NOTEBOOK_FEATURE_BLOCKS,
    score_candidates,
)
from app.services.recommendation_service import DESTINATIONS


BACKEND_DIR = Path(__file__).resolve().parents[2]
_MODEL_LOCK = RLock()
_MODEL_BUNDLE: dict[str, Any] | None = None
_MODEL_PATH: Path | None = None
_MODEL_MTIME_NS: int | None = None


class MLModelUnavailableError(RuntimeError):
    pass


def get_model_path() -> Path:
    path = Path(settings.ml_destination_model_path)
    return path if path.is_absolute() else BACKEND_DIR / path


def _validate_model_bundle(bundle: Any) -> dict[str, Any]:
    if not isinstance(bundle, dict):
        raise ValueError("ML destination model must be a dictionary bundle.")

    required_keys = {
        "destinations",
        "feature_blocks",
        "selected_model",
        "model",
        "cust_segment_codes",
        "tour_type_codes",
        "normalization",
    }
    missing = required_keys - bundle.keys()
    if missing:
        raise ValueError(
            f"ML destination model is missing keys: {sorted(missing)}"
        )

    destinations = bundle["destinations"]
    if (
        not isinstance(destinations, list)
        or len(destinations) != len(DESTINATIONS)
        or set(destinations) != set(DESTINATIONS)
    ):
        raise ValueError(
            "ML destination model catalog does not match the application."
        )
    if bundle["feature_blocks"] != NOTEBOOK_FEATURE_BLOCKS:
        raise ValueError("ML model feature order does not match the notebook.")
    if not hasattr(bundle["model"], "predict"):
        raise ValueError("ML model bundle has no prediction method.")
    return bundle


def load_model_bundle() -> dict[str, Any]:
    global _MODEL_BUNDLE, _MODEL_PATH, _MODEL_MTIME_NS

    model_path = get_model_path()
    if not model_path.is_file():
        raise MLModelUnavailableError(
            "ML model artifact was not found. Train it with "
            "`python scripts/train_ml_destination_model.py`."
        )

    modified_ns = model_path.stat().st_mtime_ns
    with _MODEL_LOCK:
        if (
            _MODEL_BUNDLE is not None
            and _MODEL_PATH == model_path
            and _MODEL_MTIME_NS == modified_ns
        ):
            return _MODEL_BUNDLE

        try:
            with model_path.open("rb") as model_file:
                bundle = pickle.load(model_file)
        except (OSError, pickle.UnpicklingError, EOFError) as exc:
            raise MLModelUnavailableError(
                f"Unable to load ML model artifact: {model_path}"
            ) from exc

        _MODEL_BUNDLE = _validate_model_bundle(bundle)
        _MODEL_PATH = model_path
        _MODEL_MTIME_NS = modified_ns
        return _MODEL_BUNDLE


def is_model_available() -> bool:
    try:
        load_model_bundle()
    except MLModelUnavailableError:
        return False
    return True


def _get_user_feature_vectors(
    db: Session,
    user_id: int,
    bundle: dict[str, Any],
) -> tuple[list[str], dict[str, list[float]]]:
    user = db.get(User, user_id)
    if user is None:
        raise ValueError("User not found.")

    statement = (
        select(
            Destination.name,
            Booking.satisfaction,
            Tour.tour_type,
            Booking.created_at,
            Booking.id,
        )
        .join(Tour, Tour.destination_id == Destination.id)
        .join(Booking, Booking.tour_id == Tour.id)
        .where(
            Booking.user_id == user_id,
            Booking.status == "COMPLETED",
        )
        .order_by(Booking.created_at.asc(), Booking.id.asc())
    )
    rows = list(db.execute(statement).all())
    if not rows:
        return [], {
            block: [0.0] * len(bundle["destinations"])
            for block in NOTEBOOK_FEATURE_BLOCKS
        }

    destinations = bundle["destinations"]
    destination_indices = {
        destination: index
        for index, destination in enumerate(destinations)
    }
    unknown_destinations = sorted(
        {row.name for row in rows} - set(destination_indices)
    )
    if unknown_destinations:
        raise ValueError(
            "Completed bookings contain destinations outside the ML catalog: "
            f"{unknown_destinations}"
        )

    segment_codes = bundle["cust_segment_codes"]
    tour_type_codes = bundle["tour_type_codes"]
    normalization = bundle["normalization"]
    segment_divisor = float(normalization["cust_segment_divisor"])
    tour_type_divisor = float(normalization["tour_type_divisor"])

    if user.cust_segment is None:
        segment_value = 0.0
    else:
        try:
            segment_value = (
                float(segment_codes[user.cust_segment]) / segment_divisor
            )
        except KeyError as exc:
            raise ValueError(
                f"Unsupported customer segment: {user.cust_segment}"
            ) from exc

    satisfaction_values: dict[str, list[float]] = {}
    tour_type_counts: dict[str, dict[str, list[int]]] = {}
    history: list[str] = []

    for row in rows:
        if row.name not in history:
            history.append(row.name)
        satisfaction_values.setdefault(row.name, [])
        if row.satisfaction is not None:
            satisfaction_values[row.name].append(
                float(row.satisfaction) / 5.0
            )

        if row.tour_type is not None:
            if row.tour_type not in tour_type_codes:
                raise ValueError(
                    f"Unsupported tour type in completed booking: {row.tour_type}"
                )
            category_counts = tour_type_counts.setdefault(row.name, {})
            count_and_last_id = category_counts.setdefault(
                row.tour_type,
                [0, 0],
            )
            count_and_last_id[0] += 1
            count_and_last_id[1] = row.id

    satisfaction_vector = [0.0] * len(destinations)
    segment_vector = [0.0] * len(destinations)
    tour_type_vector = [0.0] * len(destinations)

    for destination, index in destination_indices.items():
        ratings = satisfaction_values.get(destination, [])
        if ratings:
            satisfaction_vector[index] = float(np.mean(ratings))

        if destination in history and user.cust_segment is not None:
            segment_vector[index] = segment_value

        category_counts = tour_type_counts.get(destination, {})
        if category_counts:
            representative = max(
                category_counts,
                key=lambda category: (
                    category_counts[category][0],
                    category_counts[category][1],
                ),
            )
            tour_type_vector[index] = (
                float(tour_type_codes[representative]) / tour_type_divisor
            )

    return history, {
        "satisfaction_vector": satisfaction_vector,
        "cust_segment_vector": segment_vector,
        "tour_type_vector": tour_type_vector,
    }


def recommend_for_user(
    db: Session,
    user_id: int,
    top_k: int,
) -> dict[str, Any]:
    bundle = load_model_bundle()
    history, feature_vectors = _get_user_feature_vectors(
        db,
        user_id,
        bundle,
    )
    if not history:
        return {
            "status": "NO_INPUT",
            "history": [],
            "pattern_used": [],
            "pattern_length": 0,
            "fallback": False,
            "patterns_used": [],
            "matched_itemsets": [],
            "recommendations": [],
        }

    return recommend_from_features(
        bundle=bundle,
        history=history,
        feature_vectors=feature_vectors,
        top_k=top_k,
    )


def recommend_from_features(
    *,
    bundle: dict[str, Any],
    history: list[str],
    feature_vectors: dict[str, list[float]],
    top_k: int,
) -> dict[str, Any]:
    cleaned_history = list(
        dict.fromkeys(
            item.strip()
            for item in history
            if isinstance(item, str) and item.strip()
        )
    )
    recommendations = score_candidates(
        model=bundle["model"],
        destinations=bundle["destinations"],
        history=cleaned_history,
        feature_vectors=feature_vectors,
        top_k=top_k,
    )
    return {
        "status": "SUCCESS" if recommendations else "NO_RECOMMENDATION",
        "history": cleaned_history,
        "pattern_used": [],
        "pattern_length": 0,
        "fallback": False,
        "patterns_used": [],
        "matched_itemsets": [],
        "recommendations": recommendations,
    }


def validate_ml_model() -> dict[str, str]:
    bundle = load_model_bundle()
    return {
        "selected_model": str(bundle["selected_model"]),
        "path": str(get_model_path()),
    }
