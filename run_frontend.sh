#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT/frontend"

printf 'VITE_API_URL=http://127.0.0.1:5001/api\\n' > .env

if [ ! -x node_modules/.bin/vite ]; then
  echo "Installing frontend packages. Internet is required for this first setup..."
  npm install --no-audit --no-fund
fi

# Remove Vite's pre-bundled React Refresh cache from any prior install.
rm -rf node_modules/.vite
echo
echo "LUMORA frontend folder: $ROOT/frontend"
echo "Starting on the dedicated URL: http://127.0.0.1:5180"
echo "If port 5180 is occupied, stop the other process rather than switching ports."
exec npm run dev -- --host 127.0.0.1 --port 5180 --strictPort
