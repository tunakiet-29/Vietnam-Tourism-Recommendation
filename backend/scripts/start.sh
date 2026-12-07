#!/usr/bin/env sh
set -eu

PERSISTENT_DATA_DIR="${PERSISTENT_DATA_DIR:-/data}"
DATABASE_FILE="$PERSISTENT_DATA_DIR/app.db"
CHECKPOINT_FILE="$PERSISTENT_DATA_DIR/Vietnam_TourBookings_FPGrowth_Recommendation_V1_Checkpoint.pkl"
TRAINING_DATASET_FILE="$PERSISTENT_DATA_DIR/Vietnam_TourBookings_Filtered_V1_Checkpoint.pkl"
TRAINING_DATASET_SOURCE="data/processed/Vietnam_TourBookings_Filtered_V1_Checkpoint.pkl"
ML_MODEL_FILE="$PERSISTENT_DATA_DIR/selected_destination_model.pkl"
ML_MODEL_SOURCE="models/selected_destination_model.pkl"

mkdir -p "$PERSISTENT_DATA_DIR"

if [ ! -f "$DATABASE_FILE" ]; then
  cp data/app.db "$DATABASE_FILE"
fi

if [ ! -f "$CHECKPOINT_FILE" ]; then
  cp models/Vietnam_TourBookings_FPGrowth_Recommendation_V1_Checkpoint.pkl "$CHECKPOINT_FILE"
fi

if [ ! -f "$TRAINING_DATASET_FILE" ]; then
  cp "$TRAINING_DATASET_SOURCE" "$TRAINING_DATASET_FILE"
fi

if [ ! -f "$ML_MODEL_FILE" ] && [ -f "$ML_MODEL_SOURCE" ]; then
  cp "$ML_MODEL_SOURCE" "$ML_MODEL_FILE"
fi

export FPGROWTH_TRAINING_DATASET_PATH="${FPGROWTH_TRAINING_DATASET_PATH:-$TRAINING_DATASET_FILE}"
export ML_DESTINATION_MODEL_PATH="${ML_DESTINATION_MODEL_PATH:-$ML_MODEL_FILE}"

alembic upgrade head

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
