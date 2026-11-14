#!/usr/bin/env bash
# Start Agent Studio. Usage: ./run.sh [port]
set -e
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip install -q -r requirements.txt
[ -f .env ] || { cp .env.example .env; echo "Created .env - put your GEMINI_API_KEY in it."; }
exec uvicorn server:app --host 0.0.0.0 --port "${1:-8000}" --workers 2 --proxy-headers
