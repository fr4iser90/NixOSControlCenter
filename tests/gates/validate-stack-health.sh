#!/usr/bin/env bash
# stack-manager health watcher — pure Python logic (no PySide6, no Docker daemon).
#
# Interpreter: NCC_STACK_HEALTH_PYTHON=/path/to/bin/python, else python3.
# pytest is required, not optional — bare test functions would otherwise
# report green without ever running.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PYTHON="${NCC_STACK_HEALTH_PYTHON:-python3}"
# The test imports watch.py from the nixos/ tree — never leave bytecode there.
export PYTHONDONTWRITEBYTECODE=1

if [[ ! -x "$PYTHON" ]] && ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "FAIL: $PYTHON not found (set NCC_STACK_HEALTH_PYTHON to a python with pytest)"
  exit 1
fi

if ! "$PYTHON" -m pytest --version >/dev/null 2>&1; then
  echo "FAIL: $PYTHON has no pytest — install the python-dev package set"
  echo "      or point NCC_STACK_HEALTH_PYTHON at an interpreter that has it."
  exit 1
fi

echo "stack-health python: $PYTHON ($("$PYTHON" -m pytest --version 2>&1 | head -1))"
"$PYTHON" -m pytest "${ROOT}/tests/infrastructure/stack-manager" -q

echo "OK — stack-health gate green."