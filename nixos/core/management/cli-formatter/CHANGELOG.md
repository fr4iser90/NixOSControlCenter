# Changelog

All notable changes to the cli-formatter module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

The module is at version `1.0.0`; its history before this file predates
changelog tracking and is intentionally not reconstructed here.

## [Unreleased]

### Added
- `CHANGELOG.md` in Keep-a-Changelog form; module stays at version `1.0.0`
  (docs-only change, no migration needed).

### Changed
- `interactive/tui/` (Bubble Tea draft): the three `TODO` stub markers in
  `main.nix` are resolved as intentional placeholders — explicit comments now
  document that the draft delegates to the real `ncc module-manager` /
  `system-manager` / `ssh-manager` commands instead of reimplementing them.
  Fixed a latent eval error in the same file: it used `pkgs` without binding
  it (signature is now `{ pkgs }:`); `default.nix` passes `pkgs` accordingly.
  The draft stays unwired (no module imports `interactive/tui/default.nix`);
  live TUIs go through tui-engine / per-module `ui/tui/`.
- `doc/cli.md` now states the deliberate no-CLI design explicitly (canonical
  `_(none)_` Commands-table row + Notes): cli-formatter is the output-standards
  engine consumed via `getModuleApi "cli-formatter"`, not a command domain.
  Also fixed the file-relative SSOT links (`./standards.md` etc.).