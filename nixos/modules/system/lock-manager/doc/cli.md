# CLI — lock-manager

> SSOT: [STANDARDS](../../../../core/management/cli-formatter/doc/standards.md) · [COPY](../../../../core/management/cli-formatter/doc/copy.md)

**Status:** `compliant`

## Commands

| Command | Purpose | Dry-run | Needs root |
|---------|---------|---------|------------|
| `ncc lock discover` | Scan → snapshot (+ encrypt/upload) | no | no |
| `ncc lock restore` | Restore from snapshot | `--dry-run` | no |
| `ncc lock fetch` | List/download GitHub snapshots | N/A | no |
| `ncc lock restore-from-github` | Fetch + restore | via restore | no |

## Output contract

- discover / restore / fetch / restore-from-github: header → loading → facts → result → `Next:`
- restore dry-run: dry banner + no writes
- Nested restore under restore-from-github uses `NCC_CLI_NESTED=1`

## Self-audit

- [x] `ui = getModuleApi "cli-formatter"` in commands + restore / fetch handlers
- [x] discover / restore / fetch / restore-from-github follow §3 skeleton
- [x] Dry-run on restore
- [x] No TUI — deliberate no-TUI contract; the entry rejects `--tui` (exit 2)
- [x] README links here

## Notes

JSON snapshot payload stays raw. Compliant = main snapshot/restore `ncc lock` verbs.

## Surface ownership (TUI parity)

This module deliberately owns **no** `ui/tui/` surface:

- The `ncc lock` entry rejects `--tui` explicitly (`commands.nix`, exit 2:
  "lock has no TUI; use: ncc lock --gui") — the same no-TUI contract shape as
  `hyprland`, `hardware` and `packages`.
- The terminal story is complete without a TUI: `discover` (scan → snapshot →
  encrypt/upload), `restore` (with `--dry-run`), `fetch` and
  `restore-from-github` cover the full snapshot lifecycle scriptably — and the
  GUI page maps the same verbs.
- The TUI engine has no fallbacks: a `domainTui` wrapper without real Go files
  (`model.go` / `view.go` / `update.go` under `ui/tui/`) resolves to an
  `exit 1` stub — dead code, not parity. A snapshot-list + confirm-restore TUI
  would be feature-scale.

Consequence: an audit TUI-parity finding is not a gap here. Changing this
baseline — e.g. commissioning a Bubbletea snapshot-restore TUI — is a product
decision, not a parity fix.
