#!/usr/bin/env bash
# Serves Honest Mirror on http://localhost:$PORT (default 8000).
set -euo pipefail
cd "$(dirname "$0")"
./setup.sh
if [ -f .env ]; then set -a; . ./.env; set +a; fi
PORT="${PORT:-8000}"
echo "Honest Mirror: http://localhost:$PORT"
exec ./scripts/python.sh -m uvicorn mirror.server:app --host "${HOST:-127.0.0.1}" --port "$PORT" --log-level warning
