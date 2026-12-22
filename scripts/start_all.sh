#!/usr/bin/env bash
set -euo pipefail

echo "[1/3] Running Alembic migrations..."
alembic upgrade head

echo "[2/3] Starting background workers..."
python -m app.workers.outbox_publisher &
python -m app.workers.routing_consumer &
python -m app.workers.webhook_delivery &

echo "[3/3] Starting FastAPI server on port ${PORT:-7860}..."
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-7860}"
