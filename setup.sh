#!/usr/bin/env bash
# Creates .venv and installs what is missing. Usage: ./setup.sh [requirements file]
set -euo pipefail
cd "$(dirname "$0")"
REQ="${1:-requirements.txt}"
mkdir -p .cache/tmp
export PYTHONDONTWRITEBYTECODE=1 TMPDIR="$PWD/.cache/tmp" XDG_CACHE_HOME="$PWD/.cache"
export PIP_CACHE_DIR="$PWD/.cache/pip" PIP_DISABLE_PIP_VERSION_CHECK=1
if [ ! -x .venv/bin/python ]; then
  PY=""
  for c in "${PYTHON:-}" python3.12 python3.13 python3.11 python3.10 python3; do
    [ -n "$c" ] && command -v "$c" >/dev/null 2>&1 || continue
    if "$c" -c 'import sys; sys.exit(not (3,10) <= sys.version_info[:2] <= (3,13))' 2>/dev/null; then PY="$c"; break; fi
  done
  [ -n "$PY" ] || { echo "Python 3.10 to 3.13 is needed. Install one, or set PYTHON=/path/to/python." >&2; exit 1; }
  "$PY" -m venv --without-pip .venv
fi
# A stamp per file means later runs need no network.
STAMP=".venv/.$(basename "$REQ").ok"
if ! cat requirements*.txt | cmp -s - "$STAMP"; then
  echo "Installing packages into .venv (first run only)..."
  if .venv/bin/python -V >/dev/null 2>&1; then
    .venv/bin/python -m pip --version >/dev/null 2>&1 || .venv/bin/python -m ensurepip
    ./scripts/python.sh -m pip install -q -r "$REQ"
  else
    # Use the system interpreter's pip only to populate the local environment.
    for lib in .venv/lib/python3.*/site-packages; do
      "$(basename "$(dirname "$lib")")" -m pip install --target "$lib" -q -r "$REQ"
    done
  fi
  cat requirements*.txt > "$STAMP"
  if [ "$REQ" = requirements-dev.txt ]; then cp "$STAMP" .venv/.requirements.txt.ok; fi
fi
