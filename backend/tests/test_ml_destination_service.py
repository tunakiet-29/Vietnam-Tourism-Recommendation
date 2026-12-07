from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from app.services.ml_destination_features import (
    build_candidate_matrix,
    score_candidates,
)
from app.services.ml_destination_recommendation_service import (
    _get_user_feature_vectors,
    _validate_model_bundle,
)
from app.services.recommendation_service import DESTINATIONS
from scripts.train_ml_destination_model import build_training_users


class CandidateIndexModel:
    def predict(self, features):
        destination_count = len(DESTINATIONS)
        candidate_vectors = features[:, -destination_count:]
        return candidate_vectors @ np.arange(destination_count, dtype=float)


def _zero_feature_vectors():
    return {
        "satisfaction_vector": [0.0] * len(DESTINATIONS),
        "cust_segment_vector": [0.0] * len(DESTINATIONS),
        "tour_type_vector": [0.0] * len(DESTINATIONS),
    }


def test_candidate_matrix_excludes_visited_destinations():
    candidates, matrix = build_candidate_matrix(
        destinations=DESTINATIONS,
        history=[DESTINATIONS[0], DESTINATIONS[2]],
        feature_vectors=_zero_feature_vectors(),
    )

    assert candidates == [
        destination
        for destination in DESTINATIONS
        if destination not in {DESTINATIONS[0], DESTINATIONS[2]}
    ]
    assert matrix.shape == (len(DESTINATIONS) - 2, 4 * len(DESTINATIONS))
    assert matrix[:, -len(DESTINATIONS):].sum(axis=1).tolist() == [
        1.0
    ] * (len(DESTINATIONS) - 2)


def test_ml_recommendations_rank_unvisited_candidates():
    recommendations = score_candidates(
        model=CandidateIndexModel(),
        destinations=DESTINATIONS,
        history=[DESTINATIONS[0]],
        feature_vectors=_zero_feature_vectors(),
        top_k=3,
    )

    assert [item["destination"] for item in recommendations] == list(
        reversed(DESTINATIONS[-3:])
    )
    assert all(
        item["destination"] != DESTINATIONS[0]
        for item in recommendations
    )


def test_candidate_matrix_rejects_malformed_feature_vectors():
    features = _zero_feature_vectors()
    features["tour_type_vector"] = [0.0]

    with pytest.raises(ValueError, match="tour_type_vector"):
        build_candidate_matrix(
            destinations=DESTINATIONS,
            history=[DESTINATIONS[0]],
            feature_vectors=features,
        )


def test_user_ml_features_aggregate_bookings_using_notebook_encodings():
    rows = [
        SimpleNamespace(
            name=DESTINATIONS[0],
            satisfaction=4.0,
            tour_type="Beach",
            created_at=None,
            id=3,
        ),
        SimpleNamespace(
            name=DESTINATIONS[0],
            satisfaction=2.0,
            tour_type="Beach",
            created_at=None,
            id=4,
        ),
        SimpleNamespace(
            name=DESTINATIONS[1],
            satisfaction=None,
            tour_type="Cultural",
            created_at=None,
            id=5,
        ),
    ]

    class FakeSession:
        def get(self, _model, _user_id):
            return SimpleNamespace(cust_segment="Family")

        def execute(self, _statement):
            return SimpleNamespace(all=lambda: rows)

    bundle = {
        "destinations": DESTINATIONS,
        "cust_segment_codes": {
            "Student": 1,
            "Family": 2,
            "Corporate": 3,
            "Young Professional": 4,
        },
        "tour_type_codes": {
            "Family": 1,
            "City Break": 2,
            "Adventure": 3,
            "Beach": 4,
            "Cultural": 5,
            "Foodie": 6,
        },
        "normalization": {
            "cust_segment_divisor": 4,
            "tour_type_divisor": 6,
        },
    }

    history, features = _get_user_feature_vectors(
        FakeSession(),
        1,
        bundle,
    )

    assert history == [DESTINATIONS[0], DESTINATIONS[1]]
    assert features["satisfaction_vector"][0] == pytest.approx(0.6)
    assert features["satisfaction_vector"][1] == 0.0
    assert features["cust_segment_vector"][:2] == [0.5, 0.5]
    assert features["cust_segment_vector"][2] == 0.0
    assert features["tour_type_vector"][0] == pytest.approx(4 / 6)
    assert features["tour_type_vector"][1] == pytest.approx(5 / 6)


def test_training_table_uses_notebook_feature_schema():
    rows = []
    for user_id in ["u1", "u2"]:
        for destination in DESTINATIONS:
            rows.append(
                {
                    "customer_id": user_id,
                    "destination": destination,
                    "satisfaction": 4.0,
                    "cust_segment": "Family",
                    "tour_type": "Cultural",
                }
            )
    dataset = pd.DataFrame(rows)

    destinations, user_table, bundle = build_training_users(dataset)

    assert set(destinations) == set(DESTINATIONS)
    assert len(user_table) == 2
    assert user_table.iloc[0].destination_vector == [1] * 10
    assert bundle["feature_blocks"] == [
        "satisfaction_vector",
        "cust_segment_vector",
        "tour_type_vector",
    ]
    assert bundle["normalization"]["satisfaction_divisor"] == 5


def test_model_bundle_rejects_wrong_destination_catalog():
    with pytest.raises(ValueError, match="catalog"):
        _validate_model_bundle(
            {
                "destinations": DESTINATIONS[:-1],
                "feature_blocks": [
                    "satisfaction_vector",
                    "cust_segment_vector",
                    "tour_type_vector",
                ],
                "selected_model": "XGB Ranker",
                "model": CandidateIndexModel(),
                "cust_segment_codes": {},
                "tour_type_codes": {},
                "normalization": {},
            }
        )
