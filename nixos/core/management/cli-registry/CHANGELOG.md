# Changelog

All notable changes to the command-center module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Root TUI is now live: the generic Go TUI framework (`model.go`,
  `update.go`, `view.go`, `keymaps.go` — byte-identical copies of the
  ssh-manager/module-manager set, per the engine's per-module isolation
  contract) now lives in `ui/tui/*.go`. `buildRootTui` therefore takes
  its real branch: `ncc tui` (and bare `ncc` on headless hosts) launches
  the domain menu fed by `cliRegistry.getDomains` and runs `ncc <domain>`
  on enter. This supersedes the "no behaviour change today … remains the
  stub" note in the Fixed bullet below (that statement predates these Go
  sources). Enabled by the `lib/domain-tui.nix` `hasTuiFiles` fix in
  tui-engine (path+string concat instead of store-path interpolation).
  No option change; no version bump (law 7 N/A — additive UI, no host
  cleanup).

### Changed
- `ui/tui/update.go`: stale `// Use the toggle module script from actions.nix`
  comments replaced with honest "intentional echo stub" notes (owner decision
  C4, 2026-12-18) — comment-only, no behavior change. The stubs came with the
  framework copy that made the root TUI live.

### Fixed
- Root TUI wrapper `ui/tui/default.nix`: `modulePath` resolved one level too high (`../../..` pointed at `nixos/core/management/` instead of the module root); now `../..` (`cli-registry/`), matching the vm/lock-manager template. `modulePath` is consumed by tui-engine as `${modulePath}/ui/tui/*.go` (hasTuiFiles check + Go source copy), so the old depth would misresolve once native TUI Go files exist. No behaviour change today: cli-registry has no Go TUI sources, so `ncc tui` remains the tui-engine "no TUI implementation" stub either way.

### Removed
- Dead scaffold: `cli/command-preview.nix` + `cli/manager-preview.nix` (0 bytes, born empty in 1adf425e) deleted — no reference anywhere in the repo; the CLI implementation moved to `config.nix` in the 1.0.0 restructure ("Moved CLI implementation from `cli/default.nix` to `config.nix`"). The stale `cli/` line in `doc/architecture.md` is a doc follow-up. Audit item `cli-registry/empty-source-file`.

## [1.0.0] - 2025-12-09

### Added
- Complete restructuring to follow MODULE_TEMPLATE.md
- Proper separation of concerns: default.nix (imports only), config.nix (implementation)
- Versioning support with `_version` option
- User configuration file `command-center-config.nix` with symlink management
- Shared utilities in `lib/` directory (types.nix, utils.nix)
- Comprehensive README.md documentation
- Automatic command categorization
- Symlink management for user config files

### Changed
- **BREAKING**: Moved options from `options.core.command-center` to `options.systemConfig.command-center`
- **BREAKING**: Changed namespace from `config.core.management.system-manager.submodules.cli-registry` to `systemConfig.command-center`
- Restructured module to follow unified architecture pattern
- Moved CLI implementation from `cli/default.nix` to `config.nix`
- Moved command types from `registry/types.nix` to `lib/types.nix`
- Created utility functions in `lib/utils.nix`

### Removed
- Legacy `cli/default.nix` (archived as `cli/old-default.nix`)
- Legacy `registry/default.nix` (archived as `registry/old-default.nix`)

### Technical Details
- Module now properly implements core module pattern
- All implementation logic moved to `config.nix`
- Options properly defined in `options.nix`
- User config symlinked to `/etc/nixos/systemConfig/command-center-config.nix`
- Added proper assertions and validation
