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