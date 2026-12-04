from __future__ import annotations

import os
import pickle
import shutil
from itertools import combinations
from pathlib import Path
from threading import RLock
from typing import Any

import numpy as np
import pandas as pd

DESTINATIONS = [
    "Đà Lạt",
    "Đà Nẵng",
    "Hà Nội",
    "Hạ Long",
    "Hội An",
    "Huế",
    "Nha Trang",
    "Phú Quốc",
    "Sa Pa",
    "TP.HCM",
]
NEAREST_PATTERN_COUNT = 5

BACKEND_DIR = Path(__file__).resolve().parents[2]

# Checkpoint gốc được đóng gói cùng mã nguồn backend.
DEFAULT_CHECKPOINT_PATH = (
    BACKEND_DIR
    / "models"
    / "Vietnam_TourBookings_FPGrowth_Recommendation_V1_Checkpoint.pkl"
)

# Khi deploy, đọc đường dẫn checkpoint từ biến môi trường.
# Khi chạy local, tiếp tục sử dụng đường dẫn mặc định.
CHECKPOINT_PATH = Path(
    os.getenv(
        "FPGROWTH_CHECKPOINT_PATH",
        str(DEFAULT_CHECKPOINT_PATH),
    )
)

# Nếu chạy trên Railway và volume chưa có checkpoint,
# sao chép checkpoint gốc vào volume ở lần khởi động đầu tiên.
if (
    CHECKPOINT_PATH != DEFAULT_CHECKPOINT_PATH
    and not CHECKPOINT_PATH.exists()
):
    if not DEFAULT_CHECKPOINT_PATH.exists():
        raise FileNotFoundError(
            "Initial FP-Growth checkpoint was not found. "
            f"Expected file: {DEFAULT_CHECKPOINT_PATH}"
        )

    CHECKPOINT_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    shutil.copy2(
        DEFAULT_CHECKPOINT_PATH,
        CHECKPOINT_PATH,
    )

_MODEL_LOCK = RLock()


def _validate_checkpoint(
    checkpoint: Any,
) -> dict[str, Any]:
    if not isinstance(checkpoint, dict):
        raise TypeError("Checkpoint must be a dictionary.")

    required_keys = {
        "stage",
        "algorithm",
        "fpgrowth_filtered",
        "recommendation_policy",
    }

    missing = required_keys - set(checkpoint.keys())

    if missing:
        raise KeyError(
            f"Checkpoint is missing required keys: {sorted(missing)}"
        )

    if checkpoint["algorithm"] != "FP-Growth":
        raise ValueError(
            f"Unexpected checkpoint algorithm: {checkpoint['algorithm']}"
        )

    itemsets = checkpoint["fpgrowth_filtered"]

    if not isinstance(itemsets, pd.DataFrame):
        raise TypeError(
            "'fpgrowth_filtered' must be a pandas DataFrame."
        )

    required_columns = {
        "itemset",
        "itemset_length",
        "support",
        "user_count",
    }

    missing_columns = required_columns - set(itemsets.columns)

    if missing_columns:
        raise ValueError(
            "Frequent itemsets are missing columns: "
            f"{sorted(missing_columns)}"
        )

    destinations = checkpoint.get("destinations", DESTINATIONS)
    if destinations != DESTINATIONS:
        raise ValueError("Checkpoint destination order does not match the 10-item vector catalog.")

    vectors = checkpoint.get("pattern_vectors")
    if vectors is not None:
        vectors = np.asarray(vectors)
        if vectors.ndim != 2 or vectors.shape != (len(itemsets), len(DESTINATIONS)):
            raise ValueError("Checkpoint pattern vectors must have one 10-dimensional row per itemset.")
        if not np.isin(vectors, [0, 1]).all():
            raise ValueError("Checkpoint pattern vectors must contain only binary values.")

    return checkpoint


def load_checkpoint(
    checkpoint_path: Path = CHECKPOINT_PATH,
) -> dict[str, Any]:
    """Load and validate an FP-Growth recommendation checkpoint."""
    if not checkpoint_path.exists():
        raise FileNotFoundError(
            "FP-Growth checkpoint was not found. "
            f"Expected file: {checkpoint_path}"
        )

    with checkpoint_path.open("rb") as file:
        checkpoint = pickle.load(file)

    return _validate_checkpoint(checkpoint)

CHECKPOINT = load_checkpoint()
FPGROWTH_FILTERED = CHECKPOINT["fpgrowth_filtered"]
def reload_checkpoint(
    checkpoint: dict[str, Any] | None = None,
) -> None:
    """
    Safely activate a validated checkpoint in memory.

    If no checkpoint is supplied, load it from the active file.
    """
    global CHECKPOINT, FPGROWTH_FILTERED

    if checkpoint is None:
        new_checkpoint = load_checkpoint()
    else:
        new_checkpoint = _validate_checkpoint(checkpoint)

    with _MODEL_LOCK:
        CHECKPOINT = new_checkpoint
        FPGROWTH_FILTERED = new_checkpoint["fpgrowth_filtered"]

def parse_itemset(itemset_string: str) -> set[str]:
    """Convert a stored itemset string to a set of destination names."""
    value = itemset_string.strip()
    if value.startswith("{") and value.endswith("}"):
        value = value[1:-1]
    separator = " | " if " | " in value else ","
    return {item.strip() for item in value.split(separator) if item.strip()}


def _build_pattern_vectors(itemsets: pd.DataFrame) -> np.ndarray:
    """Derive binary vectors for a legacy checkpoint without vector metadata."""
    return np.asarray(
        [
            [int(destination in parse_itemset(itemset)) for destination in DESTINATIONS]
            for itemset in itemsets["itemset"]
        ],
        dtype=np.int8,
    ).reshape((-1, len(DESTINATIONS)))


def recommend_fpgrowth(
    history: list[str],
    top_k: int = 5,
) -> dict[str, Any]:
    """
    Match the history vector to the five nearest eligible FP-Growth itemsets.
    New destinations are decoded from itemset_vector AND NOT history_vector.
    """
    cleaned_history = list(
        dict.fromkeys(
            item.strip()
            for item in history
            if isinstance(item, str) and item.strip()
        )
    )

    if not cleaned_history:
        return {
            "status": "NO_INPUT",
            "history": [],
            "pattern_used": [],
            "pattern_length": 0,
            "fallback": False,
            "recommendations": [],
        }

    unknown_destinations = sorted(set(cleaned_history) - set(DESTINATIONS))
    if unknown_destinations:
        raise ValueError(f"Unknown destinations in history: {unknown_destinations}")

    history_set = set(cleaned_history)
    with _MODEL_LOCK:
        fpgrowth_filtered = FPGROWTH_FILTERED
        checkpoint = CHECKPOINT

    history_vector = np.asarray(
        [int(destination in history_set) for destination in DESTINATIONS],
        dtype=np.int8,
    )
    vectors = checkpoint.get("pattern_vectors")
    if vectors is None:
        vectors = _build_pattern_vectors(fpgrowth_filtered)
    else:
        vectors = np.asarray(vectors, dtype=np.int8)

    if vectors.shape != (len(fpgrowth_filtered), len(DESTINATIONS)):
        raise ValueError("The active model has invalid 10-dimensional itemset vectors.")

    intersections = np.logical_and(vectors, history_vector).sum(axis=1)
    new_destination_vectors = np.logical_and(vectors, 1 - history_vector)
    eligible = (intersections > 0) & new_destination_vectors.any(axis=1)
    eligible_indices = np.flatnonzero(eligible)

    if eligible_indices.size == 0:
        return {
            "status": "NO_RECOMMENDATION",
            "history": cleaned_history,
            "pattern_used": [],
            "pattern_length": 0,
            "fallback": False,
            "recommendations": [],
        }

    distances = np.linalg.norm(vectors[eligible_indices] - history_vector, axis=1)
    ranked_indices = sorted(
        range(len(eligible_indices)),
        key=lambda index: (
            float(distances[index]),
            -float(fpgrowth_filtered.iloc[eligible_indices[index]]["support"]),
            str(fpgrowth_filtered.iloc[eligible_indices[index]]["itemset"]),
        ),
    )[:NEAREST_PATTERN_COUNT]

    candidates: dict[str, dict[str, Any]] = {}
    for rank_index in ranked_indices:
        row_index = int(eligible_indices[rank_index])
        row = fpgrowth_filtered.iloc[row_index]
        distance = float(distances[rank_index])
        support = float(row["support"])
        decoded_destinations = [
            DESTINATIONS[index]
            for index, value in enumerate(new_destination_vectors[row_index])
            if value == 1
        ]
        for destination in decoded_destinations:
            entry = candidates.setdefault(
                destination,
                {
                    "destination": destination,
                    "score": 0.0,
                    "matched_pattern_count": 0,
                    "min_distance": distance,
                    "max_support": 0.0,
                },
            )
            entry["score"] += support / (1.0 + distance)
            entry["matched_pattern_count"] += 1
            entry["min_distance"] = min(
                entry["min_distance"],
                distance,
            )
            entry["max_support"] = max(entry["max_support"], support)

    recommendations = sorted(
        candidates.values(),
        key=lambda item: (
            -item["score"],
            item["min_distance"],
            -item["max_support"],
            item["destination"],
        ),
    )[:top_k]

    closest_row = fpgrowth_filtered.iloc[int(eligible_indices[ranked_indices[0]])]
    closest_pattern = [
        destination
        for destination in DESTINATIONS
        if destination in parse_itemset(closest_row["itemset"])
    ]
    return {
        "status": "SUCCESS" if recommendations else "NO_RECOMMENDATION",
        "history": cleaned_history,
        "pattern_used": closest_pattern,
        "pattern_length": len(closest_pattern),
        "fallback": False,
        "recommendations": recommendations,
    }


def recommend_fpgrowth_fallback(
    history: list[str],
    top_k: int = 5,
) -> dict[str, Any]:
    """
    Match the complete history first, then all shorter combinations.

    Shorter patterns contribute proportionally to their length relative to
    the complete history, matching the demo notebook's ranking policy.
    """
    cleaned_history = list(
        dict.fromkeys(
            item.strip()
            for item in history
            if isinstance(item, str) and item.strip()
        )
    )
    if not cleaned_history:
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

    unknown_destinations = sorted(
        set(cleaned_history) - set(DESTINATIONS)
    )
    if unknown_destinations:
        raise ValueError(
            f"Unknown destinations in history: {unknown_destinations}"
        )

    history_set = set(cleaned_history)
    with _MODEL_LOCK:
        itemsets = FPGROWTH_FILTERED

    def find_matches(pattern: list[str]) -> list[dict[str, Any]]:
        pattern_set = set(pattern)
        matched_rows: list[dict[str, Any]] = []

        for _, row in itemsets.iterrows():
            items = parse_itemset(str(row["itemset"]))
            if pattern_set.issubset(items) and len(items) > len(pattern_set):
                matched_rows.append(
                    {
                        "itemset": str(row["itemset"]),
                        "items": items,
                        "support": float(row["support"]),
                        "user_count": int(row["user_count"]),
                        "pattern": pattern,
                    }
                )
        return matched_rows

    def rank_candidates(
        pattern_matches: list[tuple[list[str], list[dict[str, Any]]]],
        *,
        fallback: bool,
    ) -> dict[str, Any] | None:
        candidate_records: list[dict[str, Any]] = []
        matched_itemsets: list[dict[str, Any]] = []

        for pattern, matched_rows in pattern_matches:
            pattern_weight = len(pattern) / len(cleaned_history)
            for row in matched_rows:
                matched_itemsets.append(
                    {
                        "itemset": row["itemset"],
                        "pattern": row["pattern"],
                        "support": row["support"],
                        "user_count": row["user_count"],
                    }
                )

                for destination in row["items"] - history_set:
                    candidate_records.append(
                        {
                            "destination": destination,
                            "weighted_support": (
                                row["support"] * pattern_weight
                            ),
                            "support": row["support"],
                            "source_itemset": row["itemset"],
                            "pattern_length": len(pattern),
                        }
                    )

        if not candidate_records:
            return None

        candidate_frame = pd.DataFrame(candidate_records)
        recommendations_frame = (
            candidate_frame.groupby("destination", as_index=False)
            .agg(
                score=("weighted_support", "sum"),
                matched_pattern_count=("source_itemset", "count"),
                max_support=("support", "max"),
                max_pattern_length=("pattern_length", "max"),
            )
            .sort_values(
                by=[
                    "score",
                    "matched_pattern_count",
                    "max_support",
                    "max_pattern_length",
                    "destination",
                ],
                ascending=[False, False, False, False, True],
                kind="mergesort",
            )
            .head(top_k)
            .reset_index(drop=True)
        )
        recommendations = [
            {
                "destination": str(row.destination),
                "score": float(row.score),
                "matched_pattern_count": int(row.matched_pattern_count),
                "max_support": float(row.max_support),
                "max_pattern_length": int(row.max_pattern_length),
            }
            for row in recommendations_frame.itertuples(index=False)
        ]
        patterns_used = [pattern for pattern, _ in pattern_matches]
        return {
            "status": "SUCCESS",
            "history": cleaned_history,
            "pattern_used": patterns_used[0] if patterns_used else [],
            "pattern_length": max(
                (len(pattern) for pattern in patterns_used),
                default=0,
            ),
            "fallback": fallback,
            "patterns_used": patterns_used,
            "matched_itemsets": matched_itemsets,
            "recommendations": recommendations,
        }

    full_matches = find_matches(cleaned_history)
    if full_matches:
        result = rank_candidates(
            [(cleaned_history, full_matches)],
            fallback=False,
        )
        if result is not None:
            return result

    fallback_matches: list[
        tuple[list[str], list[dict[str, Any]]]
    ] = []
    for pattern_length in range(len(cleaned_history) - 1, 1, -1):
        for pattern_tuple in combinations(cleaned_history, pattern_length):
            pattern = list(pattern_tuple)
            matched_rows = find_matches(pattern)
            if matched_rows:
                fallback_matches.append((pattern, matched_rows))

    if fallback_matches:
        result = rank_candidates(
            fallback_matches,
            fallback=True,
        )
        if result is not None:
            return result

    return {
        "status": "NO_RECOMMENDATION",
        "history": cleaned_history,
        "pattern_used": [],
        "pattern_length": 0,
        "fallback": True,
        "patterns_used": [],
        "matched_itemsets": [],
        "recommendations": [],
    }


def get_model_info() -> dict[str, Any]:
    """Return metadata about the currently loaded FP-Growth model."""
    with _MODEL_LOCK:
        checkpoint = CHECKPOINT
        itemsets = FPGROWTH_FILTERED

    return {
        "stage": checkpoint["stage"],
        "algorithm": checkpoint["algorithm"],
        "created_at": checkpoint.get("created_at"),
        "min_support": checkpoint.get("min_support"),
        "max_itemset_length": checkpoint.get("max_itemset_length"),
        "top_k": checkpoint.get("top_k"),
        "frequent_itemset_count": int(len(itemsets)),
        "vector_dimension": len(DESTINATIONS),
        "distance_metric": checkpoint.get("distance_metric", "euclidean"),
        "base_transaction_count": checkpoint.get(
            "base_transaction_count"
        ),
        "live_user_transaction_count": checkpoint.get(
            "live_user_transaction_count"
        ),
        "training_transaction_count": checkpoint.get(
            "training_transaction_count"
        ),
    }
