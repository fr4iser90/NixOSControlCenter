# Changelog

All notable changes to the System Manager module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- `lib/rename-nix-options.py`: helper that rewrites dotted Nix option names (including last-segment `key =` lines) and `_version`/`version` strings in systemConfig files, as the building block for applying option renames during module migration. It only touches an explicit `--root`/`--file` (or `NCC_SYSTEMCONFIG_ROOT`) and never walks a live tree by default. Standalone for now — not yet wired into update-modules/module-migration.
- Desktop system-update watch compares the installed revision with the public Git repo, notifies when GitHub is strictly ahead or the histories diverged, and starts a system update only for a fast-forward. NixOS stable releases stay on `ncc system check-release`.
- The update tray attaches to the running session: a Wayland socket, or an X11 `DISPLAY` socket. `XDG_SESSION_TYPE=x11` selects X11 when both exist.
- The tray stays hidden while NixOS is up to date. When an update exists it says "NixOS update available", with Development or Experimental when that is the channel this PC uses. Stable and Development are checked separately.

### Changed
- Channel handling on synced sources no longer rewrites `/etc/nixos/flake.nix`: the repo owns the pin, and a host-side bump was overwritten by the next sync. `ncc system update` now reports a newer upstream stable with repo-bump guidance (merge the release-check PR or commit the flake bump), `--with-channels` acknowledges that instead of sesting the host pin, and the dedicated `ncc system update-channels` action keeps full capability for standalone hosts.
- `ui/tui/keymaps.go`, `ui/tui/model.go` and `ui/tui/view.go` gofmt-formatted (import order, struct alignment) — whitespace-only, no behavior change. The new `tests/gates/validate-gofmt.sh` gate keeps every `.go` under `nixos/` clean from now on.
- `doc/usage.md`: new "System-Logging Collectors" section — documents the verified wiring state (owner decision C1, 2026-12-18): `system-report.nix --list-collectors` lists ten collectors, the handler wires exactly four (`profile`, `bootloader`, `bootentries`, `packages`); the five 0-byte collector files (`desktop`, `network`, `services`, `sound`, `virtualization`) are intentional placeholders, not dead scaffold.
- `ui/tui/update.go`: stale `actions.nix` toggle comment replaced with an honest "intentional echo stub" note (owner decision C4, 2026-12-18) — comment-only.
- `ui/tui/default.nix`: file-head flag on the stale, unreachable "example" — `commands.nix` imports `domain.nix`, nothing imports this file, and it calls `tuiEngine.buildTUI`, which does not exist in the engine API (a forced eval would fail). Comment-only; delete-vs-rewrite is deferred (new `docs/roadmap/deferred.md` item).

### Removed
- `lib/user-path-helper.nix`: dead eval-time helper resolving `system-manager.localSourceDir` to a nixos tree path. Orphaned when the `system-update` submodule was replaced by `handlers/system-update.nix`, which performs the same resolution at runtime (`_ncc_resolve_source_dir`: repo root vs `nixos/` subdir detection). `ncc system update --local` behavior is unchanged.
- `handlers/system-update.nix`: removed the dead `commandCenter = getModuleConfig "cli-registry"` binding — no field of it was ever read; the CLI command list comes from `registerCommandsFor`/`commandSets`, not from this config.

### Fixed
- TUI: the module list now refreshes after an enable/disable operation completes, instead of staying stale until a manual refresh.
- `ncc system update` no longer deploys Python runtime junk: the module-code sync (rsync) excludes `__pycache__/` and `*.pyc` and purges bytecode earlier syncs left on the target, and every `cp` copy path (new modules, `custom/`, generic directories) prunes it after copying. Gitignored working-tree bytecode used to ride `--local` updates into `/etc/nixos` and from there into store copies.

## [1.0.0] - 2025-12-09

### Added
- Initial release of the System Manager core module
- System update functionality with selective file copying and backup preservation
- Configuration validation and migration tools
- Version checking across core and feature modules
- Channel management for NixOS flakes and channels
- Desktop environment management and configuration
- Feature update system with automatic migration support
- API services providing config and backup helpers for other modules
- Comprehensive documentation and architectural improvements

### Technical
- Implemented proper MODULE_TEMPLATE structure with separation of concerns
- Created modular architecture with handlers, scripts, and validators
- Added symlink management for user configuration files
- Implemented backup-first approach for system updates
- Added version tracking with `_version` option in options.nix

### Core Features
- **System Updates**: Remote repository and local directory update sources
- **Configuration Management**: Validation, migration, and modular structure support
- **Version Management**: Cross-module version checking and compatibility
- **Channel Management**: NixOS channel and flake management
- **Desktop Management**: Desktop environment configuration tools

### API Services
- **Config Helpers**: Configuration file management utilities
- **Backup Helpers**: Backup creation, cleanup, and restoration utilities

### Components
- **Config Migration**: Schema-based migration from monolithic to modular config
- **Validators**: Configuration structure validation
- **Scripts**: Executable CLI commands for complex operations
- **Handlers**: Business logic orchestration for different management areas

### Dependencies
- `nix`: Package management and flake operations
- `git`: Repository management for updates
- `rsync`: Efficient file synchronization
- `bash`: Shell environment for scripts

### Documentation
- Added comprehensive README.md with architecture overview
- Created detailed SYSTEM_UPDATE_DOCUMENTATION.md
- Implemented CHANGELOG.md for version tracking
