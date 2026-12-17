# Changelog

All notable changes to the checks module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Removed
- Dead scaffold: 4 zero-byte prebuild check stubs deleted — `prebuild/checks/hardware/disk.nix` and `prebuild/checks/system/{security,services,updates}.nix`. `handlers/system-checks.nix` imports only the 9 implemented check files; `checks-config.nix` exposes only cpu/gpu/memory/users for prebuild (the postbuild passwords/filesystem/services checks are implemented inline in `scripts/postbuild-checks.nix`); no `prebuild-check-{disk,security,services,updates}` binary exists anywhere. Empty `.nix` files do not parse — any import would be a latent eval error. The remaining zero-byte `system-logging/collectors/*.nix` stubs stay parked: they belong to the deferred 10-collector feature (`components/system-logging/scripts/system-report.nix` TODO; `docs/roadmap/deferred.md`). Audit item `system-manager/empty-source-file` (partially resolved).

## [1.0.0] - 2025-12-09

### Added
- Complete restructuring to follow MODULE_TEMPLATE.md
- Proper separation of concerns: default.nix (imports only), config.nix (implementation)
- Versioning support with `_version` option
- User configuration file `checks-config.nix` with symlink management
- Shared utilities in `lib/` directory (types.nix, utils.nix)
- Comprehensive README.md documentation
- Prebuild and postbuild check organization
- Automatic symlink management for user config files

### Changed
- **BREAKING**: Moved options from `system.postbuild` to `systemConfig.core.management.system-manager.submodules.system-checks.postbuild`
- **BREAKING**: Changed command registration from `core.management.system-manager.submodules.cli-registry.commands` to `core.management.system-manager.submodules.cli-registry.commands`
- **BREAKING**: Moved implementation from multiple files to single `config.nix`
- Restructured module to follow unified architecture pattern
- Consolidated prebuild and postbuild logic into config.nix
- Updated namespace usage throughout module

### Removed
- Legacy `default.nix` config blocks (implementation moved to config.nix)
- Legacy `postbuild/default.nix` (archived as `postbuild/old-default.nix`)
- Legacy `prebuild/default.nix` (archived as `prebuild/old-default.nix`)
- Direct option definitions in sub-modules

### Technical Details
- Module now properly implements management module pattern
- All implementation logic consolidated in `config.nix`
- Options properly defined in `options.nix`
- User config symlinked to `/etc/nixos/systemConfig/checks-config.nix`
- Added proper assertions and validation
- Maintained all existing check functionality
- Improved error handling and user feedback
