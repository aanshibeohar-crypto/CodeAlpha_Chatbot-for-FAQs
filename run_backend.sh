#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT/backend"

if [ ! -f .env ]; then cp .env.example .env; fi
if [ ! -d .venv ]; then
  python3 -m venv .venv || {
    echo "Could not create the Python environment. On Ubuntu run: sudo apt update && sudo apt install -y python3-venv"
    exit 1
  }
fi
source .venv/bin/activate
if ! python -c 'import flask, sklearn, flask_cors, dotenv, pypdf, itsdangerous' >/dev/null 2>&1; then
  echo "Installing backend packages. Internet is required for this first setup..."
  python -m pip install -r requirements.txt
fi

echo "LUMORA backend folder: $ROOT/backend"
echo "Backend: http://127.0.0.1:5001"
exec python app.py
