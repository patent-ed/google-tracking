#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

if [ ! -f "config/sites.json" ]; then
  "$SCRIPT_DIR/setup_sites.command"
fi

if [ -f "config/sites.json" ]; then
  open -e "$SCRIPT_DIR/config/sites.json"
fi
