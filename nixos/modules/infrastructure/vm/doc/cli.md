# CLI — vm

> SSOT: [STANDARDS](../../../../core/management/cli-formatter/doc/standards.md) · [COPY](../../../../core/management/cli-formatter/doc/copy.md)

**Status:** `compliant`

## Commands

| Command | Purpose | Dry-run | Needs root |
|---------|---------|---------|------------|
| `ncc vm status\|list` | Libvirt status / test distros | N/A | group kvm/libvirtd |
| `ncc vm start\|stop\|destroy NAME` | Domain lifecycle | no | libvirt ACL |
| `ncc vm domains` | Machine `name=state` lines | N/A | libvirt ACL |
| `ncc vm test run\|reset <distro>` | Test VM helpers | no | group kvm |

## Output contract

- status / list / start / stop / destroy / test wrappers: header → loading → result → `Next:`
- `domains` + port/ISO path stdout: raw machine output (intentional)
- `NCC_CLI_NESTED=1` skips header / next

## Self-audit

- [x] `ui = getModuleApi "cli-formatter"` in `commands.nix`
- [x] Main `ncc vm` verbs follow §3 skeleton
- [x] `lib/vm.nix` user-facing status plain text (no emoji)
- [x] No TUI — deliberate no-TUI contract; the entry rejects `--tui` (exit 2)
- [x] README links here

## Notes

Compliant = `commands.nix` entry skeleton. `lib/vm.nix` test-runner status is plain text under delegated `test run`.

## Surface ownership (TUI parity)

This module deliberately owns **no** `ui/tui/` surface:

- The `ncc vm` entry rejects `--tui` explicitly (`commands.nix`, exit 2:
  "vm has no TUI; use: ncc vm --gui") — the same no-TUI contract shape as
  `hyprland`, `hardware` and `packages`.
- The terminal story is complete without a TUI: `status|list|domains` cover the
  libvirt inventory and `start|stop|destroy|test` cover the domain lifecycle
  and test runners — all scriptable, all covered by the CLI (and the GUI page).
- The TUI engine has no fallbacks: a `domainTui` wrapper without real Go files
  (`model.go` / `view.go` / `update.go` under `ui/tui/`) resolves to an
  `exit 1` stub — dead code, not parity. An interactive VM-lifecycle TUI would
  be feature-scale.

Consequence: an audit TUI-parity finding is not a gap here. Changing this
baseline — e.g. commissioning a Bubbletea VM-lifecycle TUI for headless hosts —
is a product decision, not a parity fix.
