from __future__ import annotations

from typing import Any

import numpy as np


NOTEBOOK_FEATURE_BLOCKS = [
    "satisfaction_vector",
    "cust_segment_vector",
    "tour_type_vector",
]


def build_candidate_matrix(
    *,
    destinations: list[str],
    history: list[str],
    feature_vectors: dict[str, list[float]],
) -> tuple[list[str], np.ndarray]:
    history_set = set(history)
    if not history_set.issubset(destinations):
        unknown = sorted(history_set - set(destinations))
        raise ValueError(f"Unknown destinations in history: {unknown}")

    raw_blocks = []
    for block in NOTEBOOK_FEATURE_BLOCKS:
        values = feature_vectors.get(block)
        if values is None or len(values) != len(destinations):
            raise ValueError(
                f"{block} must contain one value per destination."
            )
        vector = np.asarray(values, dtype=float)
        if not np.isfinite(vector).all() or (vector < 0).any() or (vector > 1).any():
            raise ValueError(f"{block} values must be finite and in [0, 1].")
        raw_blocks.append(vector)

    raw = np.concatenate(raw_blocks)
    destination_count = len(destinations)
    candidates = [
        destination
        for destination in destinations
        if destination not in history_set
    ]
    rows = []

    for destination in candidates:
        candidate_index = destinations.index(destination)
        context = raw.copy()
        for block_index in range(len(NOTEBOOK_FEATURE_BLOCKS)):
            context[block_index * destination_count + candidate_index] = 0.0
        candidate_onehot = np.zeros(destination_count, dtype=float)
        candidate_onehot[candidate_index] = 1.0
        rows.append(np.concatenate([context, candidate_onehot]))

    feature_count = 4 * destination_count
    matrix = (
        np.asarray(rows, dtype=float)
        if rows
        else np.empty((0, feature_count), dtype=float)
    )
    return candidates, matrix


def score_candidates(
    *,
    model: Any,
    destinations: list[str],
    history: list[str],
    feature_vectors: dict[str, list[float]],
    top_k: int,
) -> list[dict[str, Any]]:
    candidates, matrix = build_candidate_matrix(
        destinations=destinations,
        history=history,
        feature_vectors=feature_vectors,
    )
    if not candidates:
        return []

    if hasattr(model, "predict_proba"):
        scores = np.asarray(model.predict_proba(matrix)[:, 1], dtype=float)
    else:
        scores = np.asarray(model.predict(matrix), dtype=float).reshape(-1)

    if len(scores) != len(candidates) or not np.isfinite(scores).all():
        raise ValueError("The ML model returned invalid candidate scores.")

    ranked = sorted(
        zip(candidates, scores.tolist()),
        key=lambda item: (-float(item[1]), item[0]),
    )[:top_k]
    return [
        {
            "destination": destination,
            "score": float(score),
            "matched_pattern_count": 0,
            "max_support": 0.0,
        }
        for destination, score in ranked
    ]
