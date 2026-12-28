#!/usr/bin/env bash
# Some macOS sandboxes allow the project directory but block realpath on
# ancestors. In that case use the matching interpreter with local packages.
set -eu
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
export PIP_CACHE_DIR="$PWD/.cache/pip" PIP_DISABLE_PIP_VERSION_CHECK=1
mkdir -p .cache/tmp
export TMPDIR="$PWD/.cache/tmp" XDG_CACHE_HOME="$PWD/.cache"
if .venv/bin/python -V >/dev/null 2>&1; then
  exec .venv/bin/python "$@"
fi
for lib in .venv/lib/python3.*/site-packages; do
  [ -d "$lib" ] || continue
  py=$(basename "$(dirname "$lib")")
  export PYTHONPATH="$PWD/$lib"
  exec "$py" "$@"
done
echo "Run ./setup.sh first" >&2
exit 1
