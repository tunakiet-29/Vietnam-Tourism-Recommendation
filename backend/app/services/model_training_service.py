from __future__ import annotations

import os
import pickle
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from mlxtend.frequent_patterns import fpgrowth
from mlxtend.preprocessing import TransactionEncoder
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.booking import Booking
from app.models.destination import Destination
from app.models.tour import Tour
from app.services.recommendation_service import (
    CHECKPOINT_PATH,
    DESTINATIONS,
    load_checkpoint,
    parse_itemset,
    reload_checkpoint,
)


BACKEND_DIR = Path(__file__).resolve().parents[2]

logger_name = "app.services.model_training_service"


def load_base_transactions(
    dataset_path: Path | None = None,
) -> list[set[str]]:
    """
    Load the notebook's pickle dataset and group destinations by customer.

    The pickle must contain a dictionary with a DataFrame under "dataset".
    """
    if dataset_path is None:
        dataset_path = Path(settings.fpgrowth_training_dataset_path)

    if not dataset_path.is_absolute():
        dataset_path = BACKEND_DIR / dataset_path

    if not dataset_path.exists():
        raise FileNotFoundError(
            f"FP-Growth training dataset was not found: {dataset_path}"
        )

    checkpoint = pd.read_pickle(dataset_path)
    if not isinstance(checkpoint, dict) or "dataset" not in checkpoint:
        raise ValueError(
            "FP-Growth training pickle must be a dictionary "
            "containing a 'dataset' DataFrame."
        )

    required_columns = {
        "customer_id",
        "destination",
        "satisfaction",
        "cust_segment",
        "tour_type",
    }
    data = checkpoint["dataset"]
    if not isinstance(data, pd.DataFrame):
        raise TypeError(
            "The 'dataset' entry in the FP-Growth pickle must be a pandas DataFrame."
        )

    missing_columns = required_columns - set(data.columns)

    if missing_columns:
        raise ValueError(
            "FP-Growth dataset is missing columns: "
            f"{sorted(missing_columns)}"
        )

    data = data.copy()
    if data[["customer_id", "destination"]].isna().any().any():
        raise ValueError(
            "FP-Growth dataset contains missing customer_id or destination values."
        )

    for column in ("customer_id", "destination"):
        data[column] = data[column].astype(str).str.strip()
        if data[column].eq("").any():
            raise ValueError(
                f"FP-Growth dataset contains empty values in '{column}'."
            )

    satisfaction = pd.to_numeric(
        data["satisfaction"],
        errors="coerce",
    )
    if not satisfaction.dropna().between(0, 5).all():
        raise ValueError(
            "FP-Growth dataset satisfaction values must be between 0 and 5."
        )

    dataset_destinations = set(data["destination"].unique())
    expected_destinations = set(DESTINATIONS)
    if dataset_destinations != expected_destinations:
        missing_destinations = sorted(
            expected_destinations - dataset_destinations
        )
        unexpected_destinations = sorted(
            dataset_destinations - expected_destinations
        )
        raise ValueError(
            "FP-Growth dataset destinations do not match the fixed 10-item catalog. "
            f"Missing: {missing_destinations}; unexpected: {unexpected_destinations}."
        )

    transactions: list[set[str]] = []

    for _, customer_rows in data.groupby("customer_id", sort=True):
        destinations = {
            value.strip()
            for value in customer_rows["destination"].drop_duplicates()
            if isinstance(value, str) and value.strip()
        }

        if destinations:
            transactions.append(destinations)

    if not transactions:
        raise ValueError(
            "The base dataset contains no valid customer transactions."
        )

    return transactions


def load_live_transactions(db: Session) -> list[set[str]]:
    """
    Build transactions from completed bookings in Vietinerary.

    Database user IDs are kept separate from historical CSV customer IDs,
    because there is no confirmed identity mapping between the two sources.
    """
    statement = (
        select(
            Booking.user_id,
            Destination.name,
        )
        .select_from(Booking)
        .join(Tour, Booking.tour_id == Tour.id)
        .join(
            Destination,
            Tour.destination_id == Destination.id,
        )
        .where(Booking.status == "COMPLETED")
        .order_by(
            Booking.user_id.asc(),
            Booking.created_at.asc(),
            Booking.id.asc(),
        )
    )

    rows = db.execute(statement).all()
    destinations_by_user: dict[int, set[str]] = {}

    for user_id, destination_name in rows:
        if not isinstance(destination_name, str):
            continue

        destination_name = destination_name.strip()

        if not destination_name:
            continue

        destinations_by_user.setdefault(
            user_id,
            set(),
        ).add(destination_name)

    return [
        destinations_by_user[user_id]
        for user_id in sorted(destinations_by_user)
        if destinations_by_user[user_id]
    ]


def build_frequent_itemsets(
    transactions: list[set[str]],
    *,
    min_support: float,
    max_itemset_length: int,
) -> pd.DataFrame:
    """
    Run FP-Growth and preserve the existing checkpoint schema.

    Singleton itemsets are excluded to match the current model, which
    stores patterns containing at least two destinations.
    """
    if not transactions:
        raise ValueError(
            "Cannot train FP-Growth with an empty transaction dataset."
        )

    normalized_transactions = [
        sorted(transaction)
        for transaction in transactions
        if transaction
    ]

    if not normalized_transactions:
        raise ValueError(
            "No valid transactions remain after preprocessing."
        )

    unknown_destinations = sorted(
        {
            destination
            for transaction in normalized_transactions
            for destination in transaction
            if destination not in DESTINATIONS
        }
    )
    if unknown_destinations:
        raise ValueError(
            "Transactions contain destinations outside the 10-item vector catalog: "
            f"{unknown_destinations}"
        )

    encoder = TransactionEncoder()
    encoded_transactions = encoder.fit(
        normalized_transactions
    ).transform(normalized_transactions)

    transaction_matrix = pd.DataFrame(
        encoded_transactions,
        columns=encoder.columns_,
        dtype=bool,
    ).reindex(columns=DESTINATIONS, fill_value=False)

    frequent_itemsets = fpgrowth(
        transaction_matrix,
        min_support=min_support,
        use_colnames=True,
        max_len=max_itemset_length,
    )

    frequent_itemsets = frequent_itemsets.loc[
        frequent_itemsets["itemsets"].map(len) >= 2
    ]

    records: list[dict[str, Any]] = []
    transaction_count = len(normalized_transactions)

    for _, row in frequent_itemsets.iterrows():
        items = set(row["itemsets"])
        ordered_items = [
            destination
            for destination in DESTINATIONS
            if destination in items
        ]
        support = float(row["support"])

        records.append(
            {
                "itemset": " | ".join(ordered_items),
                "itemset_length": len(ordered_items),
                "support": support,
                "user_count": int(
                    round(support * transaction_count)
                ),
            }
        )

    result = pd.DataFrame(
        records,
        columns=[
            "itemset",
            "itemset_length",
            "support",
            "user_count",
        ],
    )

    if result.empty:
        return result

    return result.sort_values(
        by=["support", "itemset"],
        ascending=[False, True],
        kind="mergesort",
    ).reset_index(drop=True)


def build_pattern_vectors(itemsets: pd.DataFrame) -> list[list[int]]:
    """Encode each mined itemset with the notebook's fixed destination order."""
    vectors: list[list[int]] = []
    for itemset in itemsets["itemset"]:
        items = parse_itemset(str(itemset))
        vectors.append([int(destination in items) for destination in DESTINATIONS])
    return vectors


def save_checkpoint_atomically(
    checkpoint: dict[str, Any],
) -> None:
    """
    Validate a temporary checkpoint before replacing the active file.
    """
    CHECKPOINT_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temp_path: Path | None = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix="fpgrowth_checkpoint_",
            suffix=".tmp",
            dir=CHECKPOINT_PATH.parent,
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)

            pickle.dump(
                checkpoint,
                temp_file,
                protocol=pickle.HIGHEST_PROTOCOL,
            )
            temp_file.flush()
            os.fsync(temp_file.fileno())

        # Check the serialized file before touching the active checkpoint.
        validated_checkpoint = load_checkpoint(temp_path)

        if validated_checkpoint["fpgrowth_filtered"].empty:
            raise ValueError(
                "The new checkpoint contains no frequent itemsets. "
                "The current model will be preserved."
            )

        # Atomic replacement prevents a partially written checkpoint.
        os.replace(temp_path, CHECKPOINT_PATH)

        # Swap the in-memory model only after the file has been validated.
        reload_checkpoint(validated_checkpoint)

    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def retrain_model_from_database() -> dict[str, Any]:
    """
    Rebuild the FP-Growth model from the notebook pickle and live completed
    bookings, then atomically save and activate the new checkpoint.
    """
    previous_checkpoint = load_checkpoint()

    base_transactions = load_base_transactions()

    db = SessionLocal()
    try:
        live_transactions = load_live_transactions(db)
    finally:
        db.close()

    # Historical customer IDs and database user IDs have no verified mapping.
    transactions = base_transactions + live_transactions

    min_support = 0.005
    max_itemset_length = 5

    filtered_itemsets = build_frequent_itemsets(
        transactions,
        min_support=min_support,
        max_itemset_length=max_itemset_length,
    )

    if filtered_itemsets.empty:
        raise ValueError(
            "Training produced no frequent itemsets. "
            "The current checkpoint will be preserved."
        )

    trained_at = datetime.now(timezone.utc).isoformat()

    new_checkpoint = {
        "stage": previous_checkpoint["stage"],
        "created_at": trained_at,
        "algorithm": "FP-Growth",
        "destinations": DESTINATIONS.copy(),
        "pattern_vectors": build_pattern_vectors(filtered_itemsets),
        "distance_metric": "euclidean",
        "nearest_k": 5,
        "min_support": min_support,
        "max_itemset_length": max_itemset_length,
        "top_k": previous_checkpoint.get("top_k", 5),
        "fpgrowth_filtered": filtered_itemsets,
        "recommendation_policy": previous_checkpoint[
            "recommendation_policy"
        ],
        "base_transaction_count": len(base_transactions),
        "live_user_transaction_count": len(live_transactions),
        "training_transaction_count": len(transactions),
    }

    save_checkpoint_atomically(new_checkpoint)

    return {
        "status": "SUCCESS",
        "created_at": trained_at,
        "base_transaction_count": len(base_transactions),
        "live_user_transaction_count": len(live_transactions),
        "training_transaction_count": len(transactions),
        "frequent_itemset_count": len(filtered_itemsets),
    }
