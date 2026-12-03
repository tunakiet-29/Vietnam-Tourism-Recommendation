import pickle

import pandas as pd
import pytest

from app.services.model_training_service import load_base_transactions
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
