#!/usr/bin/env sh
set -eu

echo "Running Alembic migrations..."
alembic upgrade head

if [ "${DEMO_WORKSPACE_ENABLED:-true}" = "true" ]; then
  echo "Ensuring demo workspace is seeded..."
  python -m scripts.seed_demo
fi

echo "Starting Uvicorn on port ${PORT:-8000}..."
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
