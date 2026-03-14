#!/bin/bash
set -euo pipefail

SERVER_PIDS="$(pgrep -f 'python3 server.py' || true)"
if [ -z "$SERVER_PIDS" ]; then
  SERVER_PIDS="$(pgrep -f 'python server.py' || true)"
fi

if [ -n "$SERVER_PIDS" ]; then
  echo "Stopping dashboard process(es): $SERVER_PIDS"
  kill $SERVER_PIDS || true
  sleep 1

  LEFT="$(pgrep -f 'python3 server.py' || true)"
  if [ -z "$LEFT" ]; then
    LEFT="$(pgrep -f 'python server.py' || true)"
  fi
  if [ -n "$LEFT" ]; then
    echo "Force stopping remaining process(es): $LEFT"
    kill -9 $LEFT || true
  fi

  echo "Dashboard server stopped."
  read -r -p "Press Enter to close..."
  exit 0
fi

echo "No dashboard python process found."
echo "If it is running under a different command, stop it from that Terminal window."
read -r -p "Press Enter to close..."
