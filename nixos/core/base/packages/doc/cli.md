# CLI — packages

> SSOT: [STANDARDS](../../../management/cli-formatter/doc/standards.md) · [COPY](../../../management/cli-formatter/doc/copy.md)

**Status:** `compliant`

## Commands

| Command | Purpose | Dry-run | Needs root |
|---------|---------|---------|------------|
| `ncc packages` | Package management entry / help | N/A | no |
| `ncc packages add\|remove\|list` | Single nixpkgs packages | yes (`--dry-run` on mutate) | system: yes (skipped on dry-run) |
| `ncc packages search\|resolve\|try\|categories` | Store intents | N/A | no |
| `ncc packages module …` | Sets / presets | yes (`--dry-run` on add/remove) | system sets: yes (skipped on dry-run) |

## Self-audit

- [x] `ui = getModuleApi "cli-formatter"` — user lines via `ui.messages` / `ui.text.header` / `ui.tables`
- [x] Header (skipped when `NCC_CLI_NESTED=1`)
- [x] `--dry-run` on `add` / `remove` / `module add` / `module remove`: banner + preview, no writes, Next
- [x] Loading + short facts; `--verbose` gates paths/layout
- [x] success|warning|error via `ui.messages` (no custom `log_*`)
- [x] Next hints on success / actionable failure (skipped when nested)
- [x] No local colors / `echo -e` / ANSI for user status
- [x] `longHelp` matches COPY tone
- [x] README links here

## Notes

- Machine JSON (`--json`) skips human chrome.
- **`-v` / `--version`** show version. Use **`--verbose`** for technical detail (not `-v`).
- Dry-run skips `ncc-priv` / config flush / rebuild prompt.

## Surface ownership (TUI parity)

This module deliberately owns **no** `ui/tui/` surface:

- The `ncc packages` entry rejects `--tui` explicitly (`commands.nix`,
  exit 2: "packages has no TUI; use: ncc packages --gui") — the same
  no-TUI contract shape as `hyprland` and `hardware`.
- The terminal story is complete without a TUI. The GUI page is a frontend
  for this very CLI (`ui/gui/page.py` stages changes as literal
  `ncc packages` argv and flushes them through `run_packages` → the
  `ncc-packages` binary), so every GUI tab has a 1:1 CLI path:
  - Store tab → `ncc packages search | resolve | categories` (+ `try` for
    temporary shells); install/undo = `ncc packages add | remove <attr>
    [--no-build]` — exactly the argv the GUI stages.
  - Mine tab → `ncc packages list` (user and system breakdown).
  - Sets & recipes tab → `ncc packages module list | available | info |
    add | remove` (`--dry-run` on mutations).
  - System packages tab → `ncc packages list --system` and
    `ncc packages add | remove <pkg> --system` (sudo path).
- The TUI engine has no fallbacks: a `domainTui` wrapper without real Go
  files (`model.go` / `view.go` / `update.go` under `ui/tui/`) fails the
  builder (`nixos/core/management/tui-engine/config.nix`: "NO FALLBACKS …
  exit 1") — dead code, not parity. A real Bubbletea surface would be
  feature-scale (peers with Go TUIs: ~1680–1690 lines) and needs
  product/UX decisions the CLI already answers: staged commit-bar flow vs
  immediate apply, intent-search presentation without GUI, sudo elevation
  for system packages, undo semantics.

Consequence: an audit TUI-parity finding must not be read as a gap in this
module. Changing this baseline — e.g. commissioning a Bubbletea
package-browser TUI — is a product decision, not a parity fix.
