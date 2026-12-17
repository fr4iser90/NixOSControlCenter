#!/usr/bin/env bash
# HARD GATE — every .go file under nixos/ must be gofmt-clean.
#
# Why this exists: the Go sources under nixos/ (nixify web-service API, the
# ssh-manager server/client TUIs, module-manager/system-manager TUIs and the
# tui-engine template main) drifted from gofmt across waves — import order,
# struct alignment, stray blank lines. gofmt is whitespace-only, so the drift
# never broke a build; it only buried real formatting errors in diffs and made
# `gofmt -l` useless as a signal. Measured 2026-12-17: 17 of 19 files dirty.
#
# Tool availability follows the house pattern (validate-nix-parse.sh): a
# missing tool is a FAIL, never a silent skip.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
NIXOS="$ROOT/nixos"

echo "=== validate-gofmt (Go formatting under nixos/) ==="

# ── collect Go files ──────────────────────────────────────────────────────────
GO_FILES=()
while IFS= read -r -d '' f; do
  GO_FILES+=("$f")
done < <(find "$NIXOS" -name '*.go' -type f -print0 | sort -z)

if [[ ${#GO_FILES[@]} -eq 0 ]]; then
  echo "  PASS: no .go files under nixos/ — nothing to format"
  exit 0
fi

# ── resolve the formatter: host gofmt first, nix fallback second ─────────────
GOFMT=()
if command -v gofmt >/dev/null 2>&1; then
  GOFMT=(gofmt)
elif command -v nix >/dev/null 2>&1; then
  if nix shell nixpkgs#go --command gofmt --help >/dev/null 2>&1; then
    GOFMT=(nix shell nixpkgs#go --command gofmt)
  fi
fi

if [[ ${#GOFMT[@]} -eq 0 ]]; then
  echo "  FAIL: no gofmt available (neither on PATH nor via nix shell nixpkgs#go)"
  echo "        Gate fails closed — provide go (e.g. nix-shell -p go) or fix nix."
  exit 1
fi

# ── gofmt -l over every collected file ───────────────────────────────────────
set +e
DRIFT=$("${GOFMT[@]}" -l "${GO_FILES[@]}" 2>&1)
RC=$?
set -e

if [[ $RC -ne 0 ]]; then
  echo "  FAIL: gofmt exited $RC — a .go file under nixos/ does not parse"
  printf '%s\n' "$DRIFT" | head -20 | sed 's/^/    /'
  exit 1
fi

if [[ -n "$DRIFT" ]]; then
  COUNT=$(printf '%s\n' "$DRIFT" | wc -l)
  echo "  FAIL: $COUNT of ${#GO_FILES[@]} .go file(s) not gofmt-clean:"
  printf '%s\n' "$DRIFT" | sed "s|$ROOT/||;s/^/    /"
  echo ""
  echo "  Fix: nix shell nixpkgs#go --command gofmt -w <the files above>"
  exit 1
fi

echo "  PASS: all ${#GO_FILES[@]} .go files under nixos/ are gofmt-clean"
exit 0