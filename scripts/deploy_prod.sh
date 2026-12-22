#!/usr/bin/env bash
set -euo pipefail

if [ ! -f .env ]; then
  echo "Error: .env file not found. Copy .env.example to .env and set WEBHOOK_SECRET, ADMIN_API_KEY, POSTGRES_PASSWORD, and DOMAIN_NAME."
  exit 1
fi

echo "[1/4] Starting PostgreSQL and Redis..."
docker compose -f docker-compose.prod.yml up -d postgres redis

echo "[2/4] Applying database migrations..."
docker compose -f docker-compose.prod.yml run --build --rm api alembic upgrade head

echo "[3/4] Building and starting production services + Caddy HTTPS..."
docker compose -f docker-compose.prod.yml up --build -d

echo "[4/4] Verifying API health inside private network..."
docker compose -f docker-compose.prod.yml exec -T api python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/health').read().decode())"
echo "Deployment complete."
