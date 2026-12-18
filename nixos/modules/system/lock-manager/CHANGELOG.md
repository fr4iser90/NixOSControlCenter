# Changelog

All notable changes to the Lock Manager (System Discovery) module will be
documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

The module `_version` option defaults to `1.0.0` and has never been bumped —
no `migrations/` directory exists, so no host-side cleanup was ever required.
Earlier history predates changelog tracking: the repository's git history
touches this module only through repo-wide refactors (module discovery rules,
GUI domain pages, CLI documentation, doc consolidation), with no clearly
attributable module-specific milestones; no release history is reconstructed
here.

## [Unreleased]

### Added
- `CHANGELOG.md` for version tracking.

### Removed
- TUI wrapper `ui/tui/default.nix` removed together with its `commands.nix` import: the module now has an explicit No-TUI contract (`ncc lock --tui` → exit 2, "lock has no TUI; use: ncc lock --gui"), matching `hyprland`/`hardware`/`packages`. The wrapper had no Go sources (`ui/tui/*.go`), so tui-engine resolved it to an `exit 1` stub — dead code, not parity; the CLI verbs (discover/restore/fetch/restore-from-github) plus the GUI page already cover the domain. Documented in `doc/cli.md` ("Surface ownership").

### Fixed
- `commands.nix` help text: the two stale `--tui` mentions removed (help line
  "TUI (if enabled)" and the `[--gui|--tui]` usage line) — `--tui` is
  rejected with exit 2 since the No-TUI contract landed (d6cc3a11), so the
  help advertised a flag that always fails. Text-only; found in the
  2026-12-18 doc sweep.