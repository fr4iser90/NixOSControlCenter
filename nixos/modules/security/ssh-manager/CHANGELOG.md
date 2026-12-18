# Changelog

All notable changes to the SSH Manager module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

The module `_version` option is at `2.0`. This module was formed by merging the
former `ssh-server-manager` and `ssh-client-manager` modules (see
`migrations/plan-ssh-merge-v1.nix`); earlier development predates changelog
tracking, and no release history is reconstructed here.

## [Unreleased]

### Added
- `CHANGELOG.md` for version tracking.
- Descriptions for the `client.fzf.*` options and the internal
  `_dependencies`/`_conflicts` bookkeeping options, so they surface with a
  meaning in `ncc modules info` instead of undocumented defaults. The
  `client.fzf.theme.header` and `client.fzf.keybindings` descriptions state
  explicitly that the picker does not apply them yet.

### Changed
- TUI: the `ModuleEnabledMsg`/`ModuleDisabledMsg` handlers now refresh the
  module list after an enable/disable round-trip instead of silently ignoring
  the result (applied to both the `ui/tui/` and `client/ui/tui/` copies).
- TUI sources gofmt-formatted (`ui/tui/` and `client/ui/tui/`: `keymaps.go`,
  `model.go`, `update.go`, `view.go` — import order, struct alignment):
  whitespace-only, no behavior change. The new `tests/gates/validate-gofmt.sh`
  gate keeps every `.go` under `nixos/` clean from now on.
- TUI: the stale `// Use the toggle module script from actions.nix` comment
  in both `ui/tui/update.go` and `client/ui/tui/update.go` replaced with an
  honest "intentional echo stub" note (owner decision C4, 2026-12-18 —
  actions.nix was deleted in wave 16). Comment-only; the echo-stub behavior
  and the `# TODO` markers inside the bash strings stay deferred per
  `docs/roadmap/deferred.md`.