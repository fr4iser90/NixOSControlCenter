# CLI — user

> SSOT: [STANDARDS](../../../management/cli-formatter/doc/standards.md) · [COPY](../../../management/cli-formatter/doc/copy.md)

**Status:** `compliant`

## Commands

| Command | Purpose | Dry-run | Needs root |
|---------|---------|---------|------------|
| `ncc user` | Help / `--gui` | N/A | no |
| `ncc user list\|show\|whoami` | Account inventory | N/A | no |
| `ncc user create\|set\|delete` | Account mutations via `ncc-priv` | yes (`--dry-run`) | via pkexec/sudo (skipped on dry-run) |

## Self-audit

- [x] `ui = getModuleApi "cli-formatter"` in `scripts/ncc-user.nix`
- [x] Header (skipped when `NCC_CLI_NESTED=1`)
- [x] `--dry-run` on create/set/delete: banner + intended action, no `ncc-priv` write, Next
- [x] Loading / facts / success|error / Next (nested-aware)
- [x] No private ANSI for user status
- [x] Verbose detail gated with `-v` where applicable (short / machine surfaces OK)
- [x] `longHelp` matches COPY tone
- [x] README links here

## Notes

- List/show/whoami `key=value` / `--json` stay machine-plain under formatter chrome.
- **Out of scope:** `home-manager/shellInit/{bash,zsh}Init.nix` PS1 — user shell chrome, not NCC CLI.

## Surface ownership (TUI parity)

This module deliberately owns **no** `ui/tui/` surface:

- The `ncc user` entry rejects `--tui` explicitly (`commands.nix`, exit 2:
  "user has no TUI; use: ncc user --gui") — the same no-TUI contract shape as
  `hyprland`, `hardware` and `packages`.
- The terminal story is complete without a TUI: `ncc user list|show|whoami`
  cover the inventory (`key=value` / `--json`) and `ncc user create|set|delete`
  cover the mutations (via `ncc-priv`, with `--dry-run`) — a full 1:1 mirror of
  the GUI page.
- The TUI engine has no fallbacks: a `domainTui` wrapper without real Go files
  (`model.go` / `view.go` / `update.go` under `ui/tui/`) resolves to an
  `exit 1` stub — dead code, not parity. A real Bubbletea surface would be
  feature-scale (~1.7k lines) and would only mirror what the CLI already does.

Consequence: an audit TUI-parity finding is not a gap here. Changing this
baseline — e.g. commissioning a Bubbletea user-management TUI — is a product
decision, not a parity fix.
