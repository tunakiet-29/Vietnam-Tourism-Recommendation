from __future__ import annotations

import json
import os
import pickle
import unicodedata
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

from app.services.ml_destination_features import NOTEBOOK_FEATURE_BLOCKS


BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DATASET_PATH = (
    BACKEND_DIR
    / "data"
    / "processed"
    / "Vietnam_TourBookings_Filtered_V1_Checkpoint.pkl"
)
DEFAULT_MODEL_PATH = (
    BACKEND_DIR / "models" / "selected_destination_model.pkl"
)
SEED = 42
SEGMENT_CODES = {
    "Student": 1,
    "Family": 2,
    "Corporate": 3,
    "Young Professional": 4,
}
TOUR_TYPE_CODES = {
    "Family": 1,
    "City Break": 2,
    "Adventure": 3,
    "Beach": 4,
    "Cultural": 5,
    "Foodie": 6,
}


def _vietnamese_sort_key(text: str) -> tuple[Any, ...]:
    alphabet = "aăâbcdđeêfghijklmnoôơpqrstuưvwxyz"
    ranks = {letter: index for index, letter in enumerate(alphabet)}
    tone_marks = {
        "\u0300": 1,
        "\u0309": 2,
        "\u0303": 3,
        "\u0301": 4,
        "\u0323": 5,
    }
    decomposed = unicodedata.normalize("NFD", str(text).casefold())
    letters = unicodedata.normalize(
        "NFC",
        "".join(character for character in decomposed if character not in tone_marks),
    )
    primary = tuple(
        ranks.get(
            character,
            -1 if character.isspace() else len(ranks) + ord(character),
        )
        for character in letters
    )
    tones = tuple(
        tone_marks[character]
        for character in decomposed
        if character in tone_marks
    )
    return primary, tones, str(text).casefold()


def _representative_category(
    bookings: pd.DataFrame,
    column: str,
) -> str | None:
    valid = bookings[bookings[column] != "__MISSING__"]
    if valid.empty:
        return None

    counts = valid[column].value_counts()
    tied_categories = counts[counts == counts.max()].index
    candidates = valid[valid[column].isin(tied_categories)]
    ordered = candidates.sort_values(
        ["_travel_date", "_booking_date", "_booking_id", "_row_order"],
        kind="stable",
        na_position="first",
    )
    return str(ordered.iloc[-1][column])


def build_training_users(
    dataset: pd.DataFrame,
) -> tuple[list[str], pd.DataFrame, dict[str, Any]]:
    required = {
        "customer_id",
        "destination",
        "satisfaction",
        "cust_segment",
        "tour_type",
    }
    missing = required - set(dataset.columns)
    if missing:
        raise ValueError(f"Dataset is missing columns: {sorted(missing)}")

    frame = dataset.copy()
    if frame[["customer_id", "destination"]].isna().any().any():
        raise ValueError("customer_id and destination cannot be empty.")
    for column in ["customer_id", "destination"]:
        frame[column] = frame[column].astype(str).str.strip()
        if frame[column].eq("").any():
            raise ValueError(f"Column {column} contains empty values.")
    for column in ["cust_segment", "tour_type"]:
        frame[column] = (
            frame[column]
            .astype("string")
            .fillna("__MISSING__")
            .str.strip()
            .replace("", "__MISSING__")
        )
    frame["satisfaction"] = pd.to_numeric(
        frame["satisfaction"],
        errors="coerce",
    )
    if not frame.satisfaction.dropna().between(0, 5).all():
        raise ValueError("satisfaction values must be within [0, 5].")

    destinations = sorted(
        frame.destination.unique().tolist(),
        key=_vietnamese_sort_key,
    )
    if len(destinations) != 10:
        raise ValueError(
            f"Expected 10 destinations, found {len(destinations)}."
        )

    segment_codes = dict(SEGMENT_CODES)
    tour_type_codes = dict(TOUR_TYPE_CODES)
    for column, mapping in [
        ("cust_segment", segment_codes),
        ("tour_type", tour_type_codes),
    ]:
        unseen = sorted(set(frame[column]) - set(mapping) - {"__MISSING__"})
        for category in unseen:
            mapping[category] = max(mapping.values(), default=0) + 1

    frame["_row_order"] = range(len(frame))
    for column in ["travel_date", "booking_date"]:
        source = (
            frame[column]
            if column in frame
            else pd.Series(pd.NaT, index=frame.index)
        )
        frame[f"_{column}"] = pd.to_datetime(source, errors="coerce")
    frame["_booking_id"] = (
        frame["booking_id"].fillna("").astype(str)
        if "booking_id" in frame
        else ""
    )

    destination_records = []
    for (user_id, destination), bookings in frame.groupby(
        ["customer_id", "destination"],
        sort=True,
    ):
        rating = bookings.satisfaction.mean()
        segment = _representative_category(bookings, "cust_segment")
        tour_type = _representative_category(bookings, "tour_type")
        segment_code = segment_codes.get(segment, 0)
        tour_code = tour_type_codes.get(tour_type, 0)
        destination_records.append(
            {
                "user_id": user_id,
                "destination": destination,
                "destination_value": 1,
                "satisfaction_value": (
                    float(rating / 5) if pd.notna(rating) else 0.0
                ),
                "cust_segment_value": segment_code / max(segment_codes.values()),
                "tour_type_value": tour_code / max(tour_type_codes.values()),
            }
        )

    user_destination_table = pd.DataFrame(destination_records)
    user_records = []
    for user_id, rows in user_destination_table.groupby("user_id", sort=True):
        aligned = rows.set_index("destination").reindex(destinations)
        user_records.append(
            {
                "user_id": user_id,
                "destination_vector": (
                    aligned.destination_value.fillna(0).astype(int).tolist()
                ),
                "satisfaction_vector": (
                    aligned.satisfaction_value.fillna(0).tolist()
                ),
                "cust_segment_vector": (
                    aligned.cust_segment_value.fillna(0).tolist()
                ),
                "tour_type_vector": (
                    aligned.tour_type_value.fillna(0).tolist()
                ),
            }
        )

    user_table = pd.DataFrame(user_records).set_index("user_id")
    bundle_schema = {
        "destinations": destinations,
        "feature_blocks": NOTEBOOK_FEATURE_BLOCKS,
        "cust_segment_codes": segment_codes,
        "tour_type_codes": tour_type_codes,
        "normalization": {
            "satisfaction_divisor": 5,
            "cust_segment_divisor": max(segment_codes.values()),
            "tour_type_divisor": max(tour_type_codes.values()),
        },
    }
    return destinations, user_table, bundle_schema


def make_masked_candidate_rows(
    raw: np.ndarray,
    target: np.ndarray,
    user_ids: np.ndarray,
    *,
    extra_random_masks: int = 0,
    seed: int = SEED,
) -> dict[str, np.ndarray]:
    destination_count = target.shape[1]
    rng = np.random.default_rng(seed)
    features: list[np.ndarray] = []
    labels: list[int] = []
    group_sizes: list[int] = []

    def append_case(
        row_index: int,
        masked_positions: list[int],
    ) -> None:
        context = raw[row_index].copy()
        for position in masked_positions:
            context[
                [
                    position,
                    destination_count + position,
                    2 * destination_count + position,
                ]
            ] = 0.0

        candidates = np.flatnonzero(context[:destination_count] == 0)
        group_sizes.append(len(candidates))
        for candidate in candidates:
            candidate_context = context.copy()
            candidate_context[
                [
                    candidate,
                    destination_count + candidate,
                    2 * destination_count + candidate,
                ]
            ] = 0.0
            candidate_onehot = np.zeros(destination_count, dtype=float)
            candidate_onehot[int(candidate)] = 1.0
            features.append(
                np.concatenate([candidate_context, candidate_onehot])
            )
            labels.append(int(target[row_index, candidate]))

    for row_index, _user_id in enumerate(user_ids):
        visited = np.flatnonzero(raw[row_index, :destination_count] > 0)
        if len(visited) < 2:
            continue
        for hidden in visited:
            append_case(row_index, [int(hidden)])
        if extra_random_masks > 0 and len(visited) >= 3:
            for _ in range(extra_random_masks):
                mask_count = int(rng.integers(2, len(visited)))
                masked = rng.choice(visited, size=mask_count, replace=False)
                append_case(row_index, [int(position) for position in masked])

    if not features:
        raise ValueError("No evaluable multi-destination users were found.")
    return {
        "X": np.asarray(features, dtype=float),
        "y": np.asarray(labels, dtype=int),
        "group_sizes": np.asarray(group_sizes, dtype=int),
    }


def train_model(
    dataset_path: Path = DEFAULT_DATASET_PATH,
    model_path: Path = DEFAULT_MODEL_PATH,
) -> dict[str, Any]:
    with dataset_path.open("rb") as dataset_file:
        checkpoint = pickle.load(dataset_file)
    if not isinstance(checkpoint, dict) or not isinstance(
        checkpoint.get("dataset"),
        pd.DataFrame,
    ):
        raise ValueError("Dataset checkpoint must contain a 'dataset' DataFrame.")

    destinations, user_table, bundle = build_training_users(
        checkpoint["dataset"]
    )
    target = np.asarray(
        user_table.destination_vector.tolist(),
        dtype=int,
    )
    raw = np.hstack(
        [
            np.asarray(user_table[block].tolist(), dtype=float)
            for block in NOTEBOOK_FEATURE_BLOCKS
        ]
    )
    user_ids = user_table.index.to_numpy()
    train_indices, _ = train_test_split(
        np.arange(len(raw)),
        test_size=0.30,
        random_state=SEED,
    )
    train_rows = make_masked_candidate_rows(
        raw[train_indices],
        target[train_indices],
        user_ids[train_indices],
        extra_random_masks=2,
        seed=SEED,
    )

    from xgboost import XGBRanker

    model = XGBRanker(
        objective="rank:pairwise",
        n_estimators=160,
        learning_rate=0.05,
        max_depth=3,
        tree_method="hist",
        random_state=SEED,
        n_jobs=2,
        verbosity=0,
    )
    model.fit(
        train_rows["X"],
        train_rows["y"],
        group=train_rows["group_sizes"],
    )

    artifact = {
        "schema_version": 1,
        **bundle,
        "selected_model": "XGB Ranker",
        "cv_selection": {
            "method": "5-fold GroupKFold MRR",
            "notebook_selected_model": "XGB Ranker",
        },
        "seed": SEED,
        "model": model,
    }
    model_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = model_path.with_suffix(
        model_path.suffix + ".tmp"
    )
    with temporary_path.open("wb") as model_file:
        pickle.dump(artifact, model_file)
    temporary_path.replace(model_path)

    return {
        "dataset": str(dataset_path),
        "model_path": str(model_path),
        "users": len(user_table),
        "destinations": destinations,
        "training_candidate_rows": len(train_rows["y"]),
        "training_positive_rows": int(train_rows["y"].sum()),
        "selected_model": artifact["selected_model"],
    }


if __name__ == "__main__":
    dataset_path = Path(
        os.getenv(
            "FPGROWTH_TRAINING_DATASET_PATH",
            str(DEFAULT_DATASET_PATH),
        )
    )
    model_path = Path(
        os.getenv(
            "ML_DESTINATION_MODEL_PATH",
            str(DEFAULT_MODEL_PATH),
        )
    )
    if not dataset_path.is_absolute():
        dataset_path = BACKEND_DIR / dataset_path
    if not model_path.is_absolute():
        model_path = BACKEND_DIR / model_path
    print(json.dumps(train_model(dataset_path, model_path), indent=2))
