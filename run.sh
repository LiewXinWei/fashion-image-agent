#!/usr/bin/env bash
# Start Agent Studio locally (API + frontend on one port). Usage: ./run.sh [port]
set -e
cd "$(dirname "$0")/backend"
[ -f .env ] || { cp .env.example .env; echo "Created backend/.env - put your GEMINI_API_KEY in it."; }
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${1:-8000}"
