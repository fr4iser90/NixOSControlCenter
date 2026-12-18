# Changelog

All notable changes to the Network System module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed
- TUI `ui/tui/`: the placeholder wrapper (`buildDomainTui` with "not
  implemented yet" details) is replaced by a real headless WiFi picker —
  a direct `createTuiScript` whose list script scans via
  `nmcli device wifi list` (same jq mapping as `ncc network wifi scan`)
  and renders every SSID as an item with a `connect` action + secret PSK
  prompt (`ncc network wifi connect '<SSID>' --psk '<psk>'`); no WiFi
  device / empty scan degrades to a single informational item instead of
  an empty list. The generic Go TUI framework (`model.go`, `update.go`,
  `view.go`, `keymaps.go` — byte-identical copies of the ssh-manager/
  module-manager set, per the engine's per-module isolation contract) now
  lives in `ui/tui/*.go` so the tui-engine build has sources; this
  supersedes the "live runtime status still needs a native Go TUI" note
  in the Fixed bullet below (the list is now live; the stats pane stays
  eval-time config). Note: the framework substitutes `{name}`/`{arg:psk}`
  without shell escaping — SSIDs/passwords containing a single quote
  remain an edge case (spaces, the common case, are quoted in
  `actionCmd`). No option change; no version bump (law 7 N/A — additive
  UI, no host cleanup).
- `ui/tui/update.go`: stale `// Use the toggle module script from actions.nix`
  comments replaced with honest "intentional echo stub" notes (owner decision
  C4, 2026-12-18) — comment-only, no behavior change. The stubs came with the
  framework copy that added the WiFi picker.

### Removed
- `lib/wifi-secrets.nix`: dead eval-time helper that built `wifi.networks` entries from `/etc/nixos/secrets/wifi/*.psk` (orphaned since the WiFi handler switched to boot-time runtime restoration via `lib/restore-wifi-script.nix` + `lib/wifi-autoconnect-script.nix`). Nothing referenced it; saving PSKs with `ncc wifi connect` and restoring them headless is unchanged.

### Fixed
- TUI wrapper `ui/tui/default.nix`: `moduleName`/`modulePath` resolved one level too high (`../../..` pointed at `nixos/core/base`, yielding module name "base" and an empty config/command list); now `../..` (module root), matching the vm/lock-manager template. The stats pane reports WiFi management state, declarative profile count and firewall state instead of a placeholder line (eval-time config; live runtime status still needs a native Go TUI).

## [1.0.0] - 2025-12-09

### Added
- Initial release of the Network System core module
- Basic networking configuration (hostname, timezone)
- NetworkManager integration with wireless management
- Intelligent service-based firewall system
- Symlink management for user configuration
- Security warnings for unsafe service configurations

### Technical
- Implemented proper MODULE_TEMPLATE structure
- Created modular firewall system with service-based rules
- Added symlink management for centralized config access
- Implemented comprehensive configuration validation
- Added version tracking with `_version` option

### NetworkManager Features
- **Wireless Management**: Power saving and MAC randomization
- **DNS Configuration**: Configurable DNS resolution methods
- **Privacy Protection**: MAC address randomization for wireless networks

### Firewall System
- **Service-Based Rules**: Automatic rule generation from service configs
- **Exposure Control**: Local vs public service exposure levels
- **Trusted Networks**: Support for trusted network exceptions
- **Security Warnings**: Alerts for potentially unsafe configurations

### Service Integration
- **Intelligent Rules**: Automatic iptables rule generation
- **Protocol Support**: TCP/UDP protocol handling
- **Port Management**: Dynamic port opening based on service needs
- **Risk Assessment**: Security recommendations for common services

### Configuration Options
- **NetworkManager DNS**: Configurable DNS resolution ("default", "systemd-resolved", "none")
- **Firewall Networks**: Trusted network definitions (CIDR notation)
- **Service Exposure**: Granular control over service accessibility
- **Security Validation**: Automatic validation of network configurations

### Validation & Security
- **Configuration Assertions**: Hostname and timezone validation
- **Firewall Warnings**: Security alerts for risky service exposures
- **Service Recommendations**: Built-in security best practices
- **Input Validation**: Comprehensive configuration checking

### Documentation
- Added comprehensive README.md with networking concepts
- Created CHANGELOG.md for version tracking
- Included security considerations and best practices

### Architecture
- **Modular Design**: Separate components for different network aspects
- **Service-Oriented**: Firewall rules based on service configurations
- **Security-First**: Warnings and validation for network security
- **Extensible**: Easy addition of new network services and rules
