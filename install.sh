#!/usr/bin/env bash
# Installs delta (HedgeDelta) on a Mac or Linux into the folder this file is in, in a Python environment of its own.
#   bash install.sh            everything, the AI lab's libraries too (about 1 GB)
#   bash install.sh --light    delta without the lab
set -euo pipefail
cd "$(dirname "$0")"
PY=""
for c in python3.12 python3.13 python3.11 python3; do
  if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then PY=$c; break; fi
done
[ -n "$PY" ] || { echo "Python 3.11 or newer is needed: https://www.python.org/downloads/"; exit 1; }
[ -x .venv/bin/python ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --upgrade pip
WHAT="[all]"; [ "${1:-}" = "--light" ] && WHAT=""
if [ -f pyproject.toml ]; then .venv/bin/python -m pip install ".$WHAT"; else .venv/bin/python -m pip install "hedgedelta$WHAT"; fi
HOME_DIR="${HEDGEDELTA_HOME:-$HOME/HedgeDelta}"
[ -f "$HOME_DIR/data/users.duckdb" ] || { echo; echo "Make the first account, root:"; .venv/bin/delta-admin setup; }
echo
echo "Done. Type: $(pwd)/.venv/bin/delta   (or add $(pwd)/.venv/bin to your PATH)"
echo "Your data: $HOME_DIR   (type 'delta paths' for every folder and website)"
