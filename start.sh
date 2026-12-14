#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

if [ ! -d ".venv" ]; then
  echo "[INFO] Creating Python virtual environment..."
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip -q
  .venv/bin/pip install -r requirements.txt -q
fi

PORT="${PORT:-8765}"
echo "=================================================="
echo "  SEO Keyword Radar running at:"
echo "  http://127.0.0.1:${PORT}"
echo "=================================================="
exec .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port "${PORT}"
