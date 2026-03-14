#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

echo "Starting Local GA4 Dashboard..."
echo "Project folder: $SCRIPT_DIR"
echo
echo "This Terminal window controls the server."
echo "Press Ctrl+C in this window to stop it."
echo

if [ ! -f "config/sites.json" ]; then
  echo "No local site config found."
  echo "Launching the site setup wizard..."
  echo
  "$SCRIPT_DIR/setup_sites.command"
  if [ ! -f "config/sites.json" ]; then
    echo
    echo "Site setup did not create config/sites.json."
    read -r -p "Press Enter to close..."
    exit 1
  fi
fi

# Self-heal venv if it exists but lacks Python binary.
if [ -d ".venv" ] && [ ! -x ".venv/bin/python3" ] && [ ! -x ".venv/bin/python" ]; then
  echo "Existing .venv is incomplete. Recreating it..."
  rm -rf .venv
fi

if [ ! -d ".venv" ]; then
  echo "Creating virtual environment..."
  python3 -m venv .venv
fi

if [ -x ".venv/bin/python3" ]; then
  VENV_PY=".venv/bin/python3"
elif [ -x ".venv/bin/python" ]; then
  VENV_PY=".venv/bin/python"
else
  echo "Failed to locate venv python binary."
  read -r -p "Press Enter to close..."
  exit 1
fi

echo "Installing requirements in venv..."
"$VENV_PY" -m pip install -r requirements.txt

if [ ! -f "credentials.json" ] && [ -z "${GOOGLE_APPLICATION_CREDENTIALS:-}" ]; then
  echo
  echo "Missing credentials file."
  echo "Place your key at: $SCRIPT_DIR/credentials.json"
  echo "or set GOOGLE_APPLICATION_CREDENTIALS to your key path."
  echo
  read -r -p "Press Enter to close..."
  exit 1
fi

PORT="5000"
while lsof -ti tcp:"$PORT" >/dev/null 2>&1; do
  PORT="$((PORT + 1))"
done

if [ "$PORT" != "5000" ]; then
  echo "Port 5000 is busy. Using port $PORT instead."
fi

DASH_URL="http://127.0.0.1:$PORT"
echo "Opening $DASH_URL ..."
open "$DASH_URL" || true

echo
echo "Server running on $DASH_URL. Press Ctrl+C to stop."
set +e
PORT="$PORT" "$VENV_PY" server.py
STATUS=$?
set -e

echo
echo "Server exited with code $STATUS."
read -r -p "Press Enter to close..."
exit "$STATUS"
