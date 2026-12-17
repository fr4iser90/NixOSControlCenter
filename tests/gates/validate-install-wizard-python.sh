#!/usr/bin/env bash
# install-wizard Python suite — wizard logic (options SSOT via the packaged
# script tree), device discovery, preflight, remote deploy/preflight/gate checks.
#
# Mixed style: bare pytest functions (test_remote_*) + unittest classes.
# pytest is required, not optional — unittest discovery alone would report
# green while never running the bare functions.
# test_wizard_logic.py needs the packaged install script tree: it nix-builds
# one on first use unless SCRIPT_ROOT (or NCC_EXPORT_OPTIONS) already points
# at a tree with ui/gui/export-options.sh.
# PYTHONDONTWRITEBYTECODE: the suite import-loads modules out of the nixos/
# tree — bytecode written here would be runtime junk riding the next
# `system-update --local` copy.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PYTHON="${NCC_INSTALL_WIZARD_PYTHON:-python3}"

if [[ ! -x "$PYTHON" ]] && ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "FAIL: $PYTHON not found (set NCC_INSTALL_WIZARD_PYTHON to a python with pytest)"
  exit 1
fi

if ! "$PYTHON" -m pytest --version >/dev/null 2>&1; then
  echo "FAIL: $PYTHON has no pytest — install the python-dev package set"
  echo "      or point NCC_INSTALL_WIZARD_PYTHON at an interpreter that has it."
  exit 1
fi

echo "install-wizard python: $PYTHON ($("$PYTHON" -m pytest --version 2>&1 | head -1))"
PYTHONDONTWRITEBYTECODE=1 "$PYTHON" -m pytest "${ROOT}/tests/install-wizard" -q

echo "OK — install-wizard-python gate green."