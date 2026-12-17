# CLI — hardware

> SSOT: [STANDARDS](../../../management/cli-formatter/doc/standards.md) · [COPY](../../../management/cli-formatter/doc/copy.md)

**Status:** `compliant`

## Commands

| Command | Purpose | Dry-run | Needs root |
|---------|---------|---------|------------|
| `ncc hardware` | Help / `--gui` | N/A | no |
| `ncc hardware status [--json] [-v]` | Configured vs detected inventory | N/A | no |
| `ncc hardware set autoDetect=…` | Toggle `enableChecks` | yes (`--dry-run`) | yes (skipped on dry-run) |

## Self-audit

- [x] `ui = getModuleApi "cli-formatter"` in `scripts/ncc-hardware.nix`
- [x] Skeleton on status/set: header → dry banner → loading/facts → result → Next
- [x] Honor `NCC_CLI_NESTED`
- [x] `-v` gates probe details / paths
- [x] No private ANSI
- [x] `longHelp` matches COPY tone
- [x] README links here

## Notes

Human status uses `ui.tables` + messages. `--json` stays raw (no chrome).

## Surface ownership (TUI parity)

This module deliberately owns **no** `ui/tui/` surface:

- The `ncc hardware` entry rejects `--tui` explicitly (`commands.nix`,
  exit 2: "hardware has no TUI; use: ncc hardware --gui") — the same no-TUI
  contract shape as `hyprland` and `packages`.
- The terminal story is complete without a TUI:
  - `ncc hardware status [--json] [-v]` shows what the GUI page shows:
    configured vs detected enums (CPU/GPU/RAM) with match verdicts, plus the
    live probe details under `-v`; `--json` is the machine surface (GUI + scripts).
  - `ncc hardware set autoDetect=true|false [--dry-run]` is the only mutating
    control (writes `system-manager.enableChecks`); the GUI's auto-detect
    toggle maps 1:1 to it.
- The TUI engine has no fallbacks: a `domainTui` wrapper without real Go files
  (`model.go` / `view.go` / `update.go` under `ui/tui/`) resolves to
  `echo 'This module has no TUI implementation.'; exit 1` — dead code, not
  parity. A real Bubbletea surface would be feature-scale (peers with Go
  TUIs: `ssh-manager`, `system-manager`, `module-manager`) and needs
  product/UX decisions (configured-vs-detected diff presentation, staged
  auto-detect apply) that the CLI already answers.

Consequence: an audit TUI-parity finding must not be read as a gap in this
module. Changing this baseline — e.g. commissioning a Bubbletea inventory TUI
— is a product decision, not a parity fix.
