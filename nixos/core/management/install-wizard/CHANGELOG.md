# Changelog

All notable changes to the Install Wizard module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

The module `_version` option is at `1.1.0`. Development before the first dated
entry below predates changelog tracking; no release history is reconstructed
retroactively.

## [Unreleased]

### Added
- `CHANGELOG.md` for version tracking.
- `doc/architecture.md` documenting the installer pipeline: script-tree
  packaging, the init → collect → select → apply → deploy data flow, the
  layout-aware config facade (system-manager SSOT), the dry-run contract, and
  the GUI / fzf / CLI surface split.

## [1.1.0] - 2026-08-23

### Removed
- Stale feature-catalog generator
  (`scripts/ui/prompts/gen-features-from-metadata.nix`) and the legacy
  `scripts/checks` tree. The feature catalog now comes from module metadata
  via the packages API, and hardware/system checks delegate to the
  system-manager prebuild checks (SSOT,
  `scripts/lib/system-checks-bridge.nix`). Host cleanup:
  `migrations/v1.0.0-to-v1.1.0.nix` (the generator file is an orphan on hosts
  until that migration runs).

## [1.0.0] - 2026-08-10

### Added
- Initial import of the install/migrate wizard: `ncc install` entry with
  `wizard` / `dry-run` / `apply` / `shell` subcommands, PySide6 wizard and
  GUI domain page, fzf terminal menus as the non-GUI path, the packaged
  `scripts/` tree (bash bodies in sibling `*.nix` wrappers), install bases
  and host blueprints, nix-shell bootstrap, and a dry-run preview that
  writes nothing under `/etc/nixos`.