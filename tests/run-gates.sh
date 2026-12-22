#!/usr/bin/env bash
# Run all repo HARD GATEs before push/system-update.
# Agents and CI should get exit 0 from this script.
#
# Layout:
#   gates/validate-ncc-nix.sh              — nixos/ integrity + GUI catalog invariants
#   gates/validate-gofmt.sh                — all .go under nixos/ gofmt-clean
#   gates/validate-ncc-assistant-python.sh — assistant Python suite (no PySide6 needed)
#   gates/validate-install-wizard-python.sh — install-wizard Python suite (pytest required)
#   gui/validate-gui-python.sh             — GUI Python (required; set SKIP_GUI=1 only in emergencies)
#
# Strategy: tests/TESTING.md
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Self-heal: wire Git pre-commit like deepseek-harness postinstall (idempotent).
if [[ -f "$ROOT/scripts/install-git-hooks.sh" ]]; then
  bash "$ROOT/scripts/install-git-hooks.sh" >/dev/null 2>&1 || true
fi

FAIL=0

run() {
  local name="$1"
  shift
  echo ""
  echo "╔══════════════════════════════════════════════════════════╗"
  echo "║  GATE: $name"
  echo "╚══════════════════════════════════════════════════════════╝"
  if "$@"; then
    echo "  ✓ $name"
  else
    echo "  ✗ $name FAILED"
    FAIL=1
  fi
}

run "commit-docs" bash "$ROOT/tests/hooks/test-ensure-commit-docs.sh"
run "ncc-nix" bash "$ROOT/tests/gates/validate-ncc-nix.sh"
# Go formatting under nixos/ — host gofmt or nix shell nixpkgs#go fallback.
run "gofmt" bash "$ROOT/tests/gates/validate-gofmt.sh"
run "ncc-assistant-python" bash "$ROOT/tests/gates/validate-ncc-assistant-python.sh"
# install-wizard Python suite — mixed bare-pytest/unittest style, so a wrapper
# script with required pytest (unittest discover alone would skip the bare functions).
run "install-wizard-python" bash "$ROOT/tests/gates/validate-install-wizard-python.sh"
# nixos-control-center module guards — plain unittest (stdlib only), no wrapper script.
run "nixos-control-center" python3 -m unittest discover -s "$ROOT/tests/nixos-control-center" -p "test_*.py"
# nixify module guards — plain unittest (stdlib only), no wrapper script.
run "nixify" python3 -m unittest discover -s "$ROOT/tests/nixify" -p "test_*.py"
# system-manager module guards — plain unittest (stdlib only), no wrapper script.
# PYTHONDONTWRITEBYTECODE: the suite import-loads watch.py out of the nixos/ tree —
# bytecode written here would be runtime junk riding the next `system-update --local` copy.
run "system-manager" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "$ROOT/tests/system-manager" -p "test_*.py"
# packages module guard — plain unittest (stdlib only), no wrapper script.
# PYTHONDONTWRITEBYTECODE: the suite import-loads intent_store.py out of the nixos/ tree.
run "packages" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "$ROOT/tests/packages" -p "test_*.py"
# voice-control module guards — plain unittest (stdlib only), no wrapper script.
# PYTHONDONTWRITEBYTECODE: the suite import-loads voice/*.py out of the nixos/ tree —
# bytecode written here would be runtime junk riding the next `system-update --local` copy.
run "voice-control" env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s "$ROOT/tests/voice-control" -p "test_*.py"
run "stack-health" bash "$ROOT/tests/gates/validate-stack-health.sh"

if [[ "${SKIP_GUI:-}" != "1" ]]; then
  if command -v python3 >/dev/null 2>&1; then
    run "gui-python" bash "$ROOT/tests/gui/validate-gui-python.sh"
  else
    echo "FAIL: gui-python required but no python3"
    FAIL=1
  fi
else
  echo "WARN: SKIP_GUI=1 — GUI gate skipped (not for normal commits)"
fi

echo ""
if [[ "$FAIL" -ne 0 ]]; then
  echo "GATES FAILED — fix issues above before commit/push/system-update."
  echo "See tests/TESTING.md"
  exit 1
fi
echo "All gates green."
exit 0
