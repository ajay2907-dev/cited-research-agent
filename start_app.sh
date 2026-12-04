#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -f ".venv/bin/activate" ]; then
  echo "[ERROR] Virtual environment not found at .venv"
  echo "Run: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
  exit 1
fi

# shellcheck disable=SC1091
source ".venv/bin/activate"

echo "Starting VeriResearch at http://127.0.0.1:8001/ ..."
echo "Press Ctrl+C to stop the server."

(
  sleep 2
  if command -v open >/dev/null 2>&1; then
    open "http://127.0.0.1:8001/"
  elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open "http://127.0.0.1:8001/"
  fi
) &

exec uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
