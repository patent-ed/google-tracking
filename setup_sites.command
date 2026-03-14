#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

echo "GA4 Site Setup"
echo "Project folder: $SCRIPT_DIR"
echo

python3 "$SCRIPT_DIR/setup_sites.py"

echo
read -r -p "Press Enter to close..."
