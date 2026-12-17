#!/usr/bin/env bash
# Generate the autonomous-build backlog (docs/roadmap/backlog.md).
# NOT a gate — always exits 0 unless the audit itself crashes.
# Round protocol: docs/roadmap/autonomous-loop.md
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
exec python3 "$ROOT/tests/audit/audit.py" --repo-root "$ROOT" --out "$ROOT/docs/roadmap/backlog.md"