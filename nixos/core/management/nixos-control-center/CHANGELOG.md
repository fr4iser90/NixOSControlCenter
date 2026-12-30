# Changelog

All notable changes to the NixOS Control Center module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed
- `ncc-priv user-account` no longer lowercases the account name
  (`ncc_priv_normalize_username` removed; `ncc_priv_valid_username` accepts
  `A-Z` now). Capital-initial NixOS usernames can be managed again; the
  security-test suite covers the uppercase case.

### Added
- `ncc-priv user-account create|set` accept `--linger true|false`: writes the
  per-user `linger` attribute of the user module (systemConfig
  `core/base/user`), which overrides the role default for systemd lingering
  after boot. Without the flag `set` leaves the attribute untouched — an
  explicit `null` would defeat the module's `or`-default resolution.

### Removed
- Dropped the leftover demo `commands.nix` — it only looked up the internal
  `api` facade without using it and installed the `ncc-hello` example stub into
  `environment.systemPackages`. The root module registers no commands of its
  own: the root `ncc` CLI is assembled by `cli-registry` from each domain
  module's `registerCommandsFor`, and this module's privileged helpers
  (`ncc-priv`, `ncc-priv-run`, `ncc-priv-security-tests`) are installed
  directly by `scripts/privileged-helper.nix` (see `doc/cli.md`).
- Dead scaffold: 3 zero-byte files `api/{cli-formatter,cli-registry,nixos-control-center}.nix` deleted. The module API convention is the root `api.nix` — discovery (`getModuleApi`) imports `<module>/api.nix`, never an `api/` directory; nothing referenced the directory and its files were born empty in 1adf425e. Resolves the Wave-1 follow-up (e). Audit item `nixos-control-center/empty-source-file`.

## [1.0.0]

Earlier history predates changelog tracking: the module shipped as part of the
initial NCC control-center layout with `_version` 1.0.0, and no release notes
were kept before this file existed.