# CLI — desktop

> SSOT: [STANDARDS](../../../management/cli-formatter/doc/standards.md) · [COPY](../../../management/cli-formatter/doc/copy.md)

**Status:** `compliant`

## Commands

| Command | Purpose | Dry-run | Needs root |
|---------|---------|---------|------------|
| `ncc desktop` | Help / `--gui` | N/A | no |
| `ncc desktop status` | Current settings (`key=value`) | N/A | no |
| `ncc desktop set …` | Write desktop settings (+ optional `--rebuild`) | yes (`--dry-run`) | yes (skipped on dry-run) |

## Self-audit

- [x] `ui = getModuleApi "cli-formatter"` in `scripts/desktop-set.nix`
- [x] Skeleton: header → dry banner → loading/facts → work → result → Next
- [x] Honor `NCC_CLI_NESTED`
- [x] `--verbose` gates paths/layout
- [x] No local colors / `echo -e` / ANSI
- [x] `longHelp` matches COPY tone
- [x] README links here

## Notes

`status` stays machine-friendly `key=value`. Mutating `set` owns the UX skeleton.

## Surface ownership (TUI parity)

This module deliberately owns **no** `ui/tui/` surface:

- The `ncc desktop` entry rejects `--tui` explicitly (`commands.nix`, exit 2:
  "desktop has no TUI; use: ncc desktop --gui") — the same no-TUI contract
  shape as `hyprland`, `hardware` and `packages`.
- The terminal story is complete without a TUI: `ncc desktop status` shows the
  configured environment / display manager / display server / theme as
  `key=value`, and `ncc desktop set …` (with `--dry-run`) is the only mutating
  control — both map 1:1 to the GUI page.
- The TUI engine has no fallbacks: a `domainTui` wrapper without real Go files
  (`model.go` / `view.go` / `update.go` under `ui/tui/`) resolves to an
  `exit 1` stub — dead code, not parity. A real Bubbletea surface would be
  feature-scale and would answer no question the CLI does not already answer.

Consequence: an audit TUI-parity finding is not a gap here. Changing this
baseline — e.g. commissioning a Bubbletea desktop-settings TUI — is a product
decision, not a parity fix.
