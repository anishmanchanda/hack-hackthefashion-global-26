#!/usr/bin/env bash
# Installs what it needs, then runs every automated test. Non-zero exit on any failure.
set -uo pipefail
cd "$(dirname "$0")"
./setup.sh requirements-dev.txt || exit 1
mkdir -p .cache
export PYTHONDONTWRITEBYTECODE=1
PY=./scripts/python.sh
if [ ! -f dist/results.js ] || [ data/saved/index.json -nt dist/results.js ] || [ data/results/evaluation.json -nt dist/results.js ]; then
  $PY scripts/build_static.py || exit 1
fi
# The groups do not depend on each other, so they run side by side.
$PY -m pytest --rootdir=. --confcutdir=tests --import-mode=importlib -q -p no:cacheprovider tests/test_checks.py >.cache/checks.log 2>&1 & A=$!
$PY -m pytest --rootdir=. --confcutdir=tests --import-mode=importlib -q -p no:cacheprovider tests/test_app.py >.cache/app.log 2>&1 & B=$!
$PY tests/ui_check.py >.cache/ui.log 2>&1 & C=$!
FAIL=0
wait $A || FAIL=1; echo "== checks"; tail -n 40 .cache/checks.log
wait $B || FAIL=1; echo "== app"; tail -n 40 .cache/app.log
wait $C || FAIL=1; echo "== browser"; tail -n 40 .cache/ui.log
[ $FAIL = 0 ] && echo "All tests passed." || echo "Some tests failed."
exit $FAIL
