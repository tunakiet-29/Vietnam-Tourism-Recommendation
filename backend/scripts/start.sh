#!/usr/bin/env sh
set -eu

PERSISTENT_DATA_DIR="${PERSISTENT_DATA_DIR:-/data}"
DATABASE_FILE="$PERSISTENT_DATA_DIR/app.db"
CHECKPOINT_FILE="$PERSISTENT_DATA_DIR/Vietnam_TourBookings_FPGrowth_Recommendation_V1_Checkpoint.pkl"

mkdir -p "$PERSISTENT_DATA_DIR"

if [ ! -f "$DATABASE_FILE" ]; then
  cp data/app.db "$DATABASE_FILE"
fi

if [ ! -f "$CHECKPOINT_FILE" ]; then
  cp models/Vietnam_TourBookings_FPGrowth_Recommendation_V1_Checkpoint.pkl "$CHECKPOINT_FILE"
fi

alembic upgrade head

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
