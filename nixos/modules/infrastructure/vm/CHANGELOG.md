# Changelog

All notable changes to the VM module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

The internal `_version` option sits at `1.0.0` and has never been bumped; no
release ever required host-side cleanup, so the module has no `migrations/`.
Development predates changelog tracking; the milestones below are taken from
the repository's git history, not from tagged releases.

## [Unreleased]

### Added
- `CHANGELOG.md` for version tracking.

### Removed
- TUI wrapper `ui/tui/default.nix` removed together with its `commands.nix` import: the module now has an explicit No-TUI contract (`ncc vm --tui` → exit 2, "vm has no TUI; use: ncc vm --gui"), matching `hyprland`/`hardware`/`packages`. The wrapper had no Go sources (`ui/tui/*.go`), so tui-engine resolved it to an `exit 1` stub — dead code, not parity; the CLI verbs (status/list/domains/start/stop/destroy/test) plus the GUI page already cover the domain. Documented in `doc/cli.md` ("Surface ownership"). The 2026-02-27 "lightweight TUI surface" milestone below is thereby superseded.
- Orphaned `core/` subtree removed (`core/default.nix` + `core/storage.nix`) — the follow-up the 14-empty-files bullet below flagged as "a candidate for deletion". `default.nix` only imports `options.nix` + `commands.nix` (+ optional `testing/`), so `core/` was never loaded as a module and `virtualisation.management.storage` (declared solely in `core/storage.nix`) was never an active option — zero host impact, no migration. The real VM-image tmpfiles management lives in `default.nix` over `cfg.stateDir` and is untouched. The separate dead `storage.enable` option (`options.nix`, null consumers, seeded `= false` by `template-config.nix`) is intentionally left in place: removing a declared option is breaking (a host config.nix carrying `storage.enable = false` would fail eval) and there is no option-removal migration mechanism yet — parked for an owner decision.
- 14 empty (0-byte) scaffold files that nothing imports or references (verified:
  module discovery requires `default.nix` + `options.nix` per directory, so
  `core/`, `base/config/`, `containers/`, and `iso-manager/` are never loaded as
  modules; `default.nix` only imports `options.nix`, `commands.nix`, and optional
  `testing/`; `lib/default.nix` — imported by `ui/tui/` as a directory — only
  pulls in `distros`/`vm`/`types`): the whole `base/config/` tree
  (`default.nix`, `network.nix`, `storage.nix`), the `containers/` tree
  (`default.nix`, `engines/docker.nix`, `engines/podman.nix`,
  `templates/default.nix`), the `iso-manager/` directory (functionality lives in
  `lib/iso-manager.nix`, imported by `lib/vm.nix`), `core/networking.nix` +
  `core/monitoring.nix`, and `lib/networking.nix` + `lib/storage.nix`. Empty
  `.nix` files do not parse at all, so any import of one would be a latent eval
  error. The dead `core/default.nix` still listed the removed `networking.nix`;
  the import-path gate (`validate-nix-import-paths`) requires existing targets,
  so that one dangling reference was dropped. `core/default.nix` +
  `core/storage.nix` are not 0 bytes and stay otherwise untouched — the whole
  `core/` subtree is unreferenced and a candidate for a follow-up deletion.

### Changed
- `doc/usage.md` (docs-only): the parked `storage.enable` decision (owner,
  2026-12-18) is recorded — the option stays declared but is now explicitly
  documented as **inert** ("declared, not wired": accepted by the module,
  zero consumers, no effect). The basic-usage example no longer seeds
  `storage.enable = true`, Use Case 2 and the Storage-Management section
  are marked as placeholder/planned, and the `storage.enable` option entry
  carries a status note. Removal remains rejected (breaking for host
  configs carrying the option; no option-removal migration mechanism).
  Docs-only ⇒ no version bump (law 7 N/A).

## Historical milestones (git history, not tagged releases)

- **2025-12-08 – 2025-12-14** — The module tree first appears under
  `nixos/features/infrastructure/vm/` (`b2d616c5`) and is relocated to the
  current `nixos/modules/infrastructure/vm/` layout (`2100cbc8`): QEMU driver
  under `machines/drivers/`, `iso-manager/`, the `lib/` helpers, and the
  `core/` and `containers/` subsystems.
- **2026-02-22** — VM management CLI commands added (`commands.nix`,
  `4ac41531`), together with improved testing configuration.
- **2026-02-27** — Lightweight TUI surface added (`ui/tui/default.nix`,
  `d3d3cf56`) during the tui-engine wave.
- **2026-07-19** — Guest network configuration enhanced for Windows and Linux
  guests (`63553933`).
- **2026-08-08 – 2026-08-27** — GUI and docs consolidation: GUI domain page
  (`ui/gui/page.py`, `a9f7f646`), Assistant domain pack (`ai/manifest.nix`,
  `49e2b85f`), and module docs moved under `doc/` with lowercase names
  (`5920933a`).