import pickle

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.services.recommendation_service as recommendation_service
from app.models.base import Base
from app.services.model_training_service import (
    build_frequent_itemsets,
    build_pattern_vectors,
    load_base_transactions,
)
from app.services.recommendation_settings_service import (
    get_recommendation_method,
    recommend_with_active_method,
    set_recommendation_method,
)
from app.services.recommendation_service import DESTINATIONS


def _write_dataset(path, dataset):
    with path.open("wb") as file:
        pickle.dump({"dataset": dataset}, file)


def test_load_base_transactions_reads_notebook_checkpoint(tmp_path):
    rows = [
        {
            "customer_id": f"customer-{index}",
            "destination": destination,
            "satisfaction": 5,
            "cust_segment": "regular",
            "tour_type": "leisure",
        }
        for index, destination in enumerate(DESTINATIONS)
    ]
    rows.append({**rows[0]})
    dataset_path = tmp_path / "training.pkl"
    _write_dataset(dataset_path, pd.DataFrame(rows))

    transactions = load_base_transactions(dataset_path)

    assert len(transactions) == len(DESTINATIONS)
    assert set.union(*transactions) == set(DESTINATIONS)
    assert transactions[0] == {DESTINATIONS[0]}


def test_load_base_transactions_rejects_non_notebook_pickle(tmp_path):
    dataset_path = tmp_path / "training.pkl"
    with dataset_path.open("wb") as file:
        pickle.dump({"wrong_key": pd.DataFrame()}, file)

    with pytest.raises(ValueError, match="'dataset' DataFrame"):
        load_base_transactions(dataset_path)


def test_load_base_transactions_rejects_unknown_destinations(tmp_path):
    rows = [
        {
            "customer_id": f"customer-{index}",
            "destination": destination,
            "satisfaction": 5,
            "cust_segment": "regular",
            "tour_type": "leisure",
        }
        for index, destination in enumerate(DESTINATIONS[:-1])
    ]
    rows.append(
        {
            "customer_id": "unexpected",
            "destination": "Unknown",
            "satisfaction": 5,
            "cust_segment": "regular",
            "tour_type": "leisure",
        }
    )
    dataset_path = tmp_path / "training.pkl"
    _write_dataset(dataset_path, pd.DataFrame(rows))

    with pytest.raises(ValueError, match="destinations do not match"):
        load_base_transactions(dataset_path)


def test_frequent_itemsets_use_notebook_destination_order():
    transactions = [
        {DESTINATIONS[0], DESTINATIONS[2]},
        {DESTINATIONS[0], DESTINATIONS[2]},
        {DESTINATIONS[0]},
    ]

    itemsets = build_frequent_itemsets(
        transactions,
        min_support=0.1,
        max_itemset_length=5,
    )
    pair = itemsets.loc[itemsets["itemset_length"] == 2].iloc[0]
    vectors = build_pattern_vectors(itemsets)
    pair_vector = vectors[itemsets.index.get_loc(pair.name)]

    assert pair["itemset"] == f"{DESTINATIONS[0]} | {DESTINATIONS[2]}"
    assert pair_vector == [
        int(destination in {DESTINATIONS[0], DESTINATIONS[2]})
        for destination in DESTINATIONS
    ]


def test_notebook_patterns_produce_backend_recommendations():
    transactions = [
        {DESTINATIONS[0], DESTINATIONS[2]},
        {DESTINATIONS[0], DESTINATIONS[2]},
        {DESTINATIONS[0]},
    ]
    itemsets = build_frequent_itemsets(
        transactions,
        min_support=0.1,
        max_itemset_length=5,
    )
    previous_checkpoint = recommendation_service.CHECKPOINT
    trained_checkpoint = {
        **previous_checkpoint,
        "fpgrowth_filtered": itemsets,
        "pattern_vectors": build_pattern_vectors(itemsets),
    }

    try:
        recommendation_service.reload_checkpoint(trained_checkpoint)
        result = recommendation_service.recommend_fpgrowth(
            [DESTINATIONS[0]],
            top_k=5,
        )
    finally:
        recommendation_service.reload_checkpoint(previous_checkpoint)

    assert result["status"] == "SUCCESS"
    assert DESTINATIONS[2] in {
        item["destination"] for item in result["recommendations"]
    }
    assert DESTINATIONS[0] not in {
        item["destination"] for item in result["recommendations"]
    }


def test_fallback_method_uses_full_history_before_backoff(monkeypatch):
    history = [DESTINATIONS[0], DESTINATIONS[1]]
    itemsets = pd.DataFrame(
        [
            {
                "itemset": " | ".join(
                    [*history, DESTINATIONS[2]]
                ),
                "support": 0.6,
                "user_count": 12,
            },
            {
                "itemset": " | ".join(
                    [DESTINATIONS[0], DESTINATIONS[3]]
                ),
                "support": 0.9,
                "user_count": 18,
            },
        ]
    )
    monkeypatch.setattr(
        recommendation_service,
        "FPGROWTH_FILTERED",
        itemsets,
    )

    result = recommendation_service.recommend_fpgrowth_fallback(
        history
    )

    assert result["fallback"] is False
    assert result["patterns_used"] == [history]
    assert result["recommendations"][0]["destination"] == DESTINATIONS[2]
    assert result["recommendations"][0]["score"] == pytest.approx(0.6)


def test_fallback_method_tries_all_shorter_combinations(monkeypatch):
    history = DESTINATIONS[:3]
    itemsets = pd.DataFrame(
        [
            {
                "itemset": " | ".join(
                    [DESTINATIONS[0], DESTINATIONS[1], DESTINATIONS[3]]
                ),
                "support": 0.6,
                "user_count": 12,
            },
            {
                "itemset": " | ".join(
                    [DESTINATIONS[0], DESTINATIONS[2], DESTINATIONS[4]]
                ),
                "support": 0.3,
                "user_count": 6,
            },
            {
                "itemset": " | ".join(
                    [DESTINATIONS[1], DESTINATIONS[2], DESTINATIONS[5]]
                ),
                "support": 0.9,
                "user_count": 18,
            },
        ]
    )
    monkeypatch.setattr(
        recommendation_service,
        "FPGROWTH_FILTERED",
        itemsets,
    )

    result = recommendation_service.recommend_fpgrowth_fallback(
        history
    )

    assert result["fallback"] is True
    assert result["patterns_used"] == [
        [DESTINATIONS[0], DESTINATIONS[1]],
        [DESTINATIONS[0], DESTINATIONS[2]],
        [DESTINATIONS[1], DESTINATIONS[2]],
    ]
    recommended = {
        item["destination"]: item
        for item in result["recommendations"]
    }
    assert recommended[DESTINATIONS[3]]["score"] == pytest.approx(0.4)
    assert recommended[DESTINATIONS[4]]["score"] == pytest.approx(0.2)
    assert recommended[DESTINATIONS[5]]["score"] == pytest.approx(0.6)
    assert all(
        item["max_pattern_length"] == 2
        for item in result["recommendations"]
    )


def test_recommendation_method_setting_persists_in_database():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)

    try:
        with Session(engine) as db:
            assert get_recommendation_method(db) == "euclidean"
            set_recommendation_method(db, "fallback")

        with Session(engine) as db:
            assert get_recommendation_method(db) == "fallback"
    finally:
        engine.dispose()


def test_recommendation_method_setting_rejects_unknown_method():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)

    try:
        with Session(engine) as db:
            with pytest.raises(ValueError, match="Unsupported"):
                set_recommendation_method(db, "unknown")
    finally:
        engine.dispose()


def test_active_recommendation_method_dispatches_from_database(
    monkeypatch,
):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)

    def run_fallback(history, top_k):
        return {
            "status": "SUCCESS",
            "history": history,
            "pattern_used": [],
            "pattern_length": 0,
            "fallback": True,
            "recommendations": [],
        }

    monkeypatch.setattr(
        "app.services.recommendation_settings_service.recommend_fpgrowth_fallback",
        run_fallback,
    )

    try:
        with Session(engine) as db:
            set_recommendation_method(db, "fallback")
            result = recommend_with_active_method(
                db,
                [DESTINATIONS[0]],
                5,
            )

        assert result["algorithm"] == (
            "FP-Growth: full-history matching with fallback"
        )
        assert result["fallback"] is True
    finally:
        engine.dispose()
