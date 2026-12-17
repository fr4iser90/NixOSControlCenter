# Changelog

All notable changes to the Module Manager module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed
- `ui/tui/keymaps.go`, `ui/tui/model.go` and `ui/tui/view.go` gofmt-formatted (import order, struct alignment) — whitespace-only, no behavior change. The new `tests/gates/validate-gofmt.sh` gate keeps every `.go` under `nixos/` clean from now on.

### Fixed
- `ncc modules --tui` wrapper no longer execs a binary name the build never produces: `ui/tui/module-manager-tui.nix` exec'd `${bubbleTeaBinary}/bin/module-manager-tui`, but `createTuiBinary` (tui-engine) names the Go binary after the generated go.mod module path (`core/management/tui-engine` → `bin/tui-engine`), not after `pname` — the same name `createTuiScript` execs. The wrapper now execs `bin/tui-engine`, so `ncc-module-manager-tui` actually starts the Bubble Tea TUI instead of failing with "No such file or directory".
- TUI enable/disable no longer leaves a stale list: the `ModuleEnabledMsg`/`ModuleDisabledMsg` handlers in `ui/tui/update.go` ignored the command result, so the module list was never refreshed after a toggle. They now guard on `msg.Error` and re-run `refreshModulesCmd()`, matching the ssh-manager/system-manager refresh pattern. `ui/tui/update.go` additionally gofmt-formatted (import order, stray blank line).

### Removed
- Dropped the stray duplicate `ui/tui/tui copy.nix`: an old copy of the TUI build script (Dec 2025) superseded by `module-manager-tui.nix`. Nothing referenced it, and as dead weight in the module tree it shipped into every deployed copy.
- Dropped dead `ui/tui/tui.nix`: never imported by any file (repo-wide grep; no commit ever added an import — `git log -S` clean), and its only content referenced a phantom API (`tuiEngine.templates."5panel".createTUI` — tui-engine's api surface is `isEnabled`/`disabledHint`/`createTuiScript`/`createTuiBinary`/`tuiEngineSrc`/`domainTui`; no `templates` attribute exists, so the file could not even evaluate). Superseded in practice by `module-manager-tui.nix`.

## [1.0.0] - 2025-12-09

### Added
- Initial release of the Module Manager core module
- Dynamic module discovery from `systemConfig.core.base.*`, `systemConfig.management.*`, and `systemConfig.modules.*`
- Modern Bubble Tea TUI interface for module management (`ncc module-manager` command)
- Automatic configuration file generation for different module categories
- Real-time module status display
- Automatic system rebuild after module changes
- Symlink management for user configuration
- Utility library functions in `lib/default.nix`
- Comprehensive documentation and README

### Technical
- Implemented proper MODULE_TEMPLATE structure with separation of concerns
- Created module-manager-config.nix for future extensibility
- Added symlink management in config.nix for centralized config access
- Extracted utility functions from handlers to dedicated lib/ directory
- Added version tracking with `_version` option in options.nix

### Categories Supported
- **System modules**: Core OS functionality (default enabled)
- **Management modules**: System management tools (default enabled)
- **Feature modules**: Optional user features (default disabled)

### Dependencies
- `Bubble Tea`: Modern terminal UI framework for interactive module management
- `nix`: For configuration evaluation and system rebuilds
- `bash`: Shell environment for script execution
