# Changelog

All notable changes to the Desktop System module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed
- TUI wrapper `ui/tui/default.nix`: `moduleName`/`modulePath` resolved one level too high (`../../..` pointed at `nixos/core/base`, yielding module name "base" and an empty config/command list); now `../..` (module root), matching the vm/lock-manager template. The stats pane reports configured environment, display manager and display server instead of a placeholder line (eval-time config; live runtime status still needs a native Go TUI).

### Removed
- Dead scaffold: 12 zero-byte files `components/display-managers/{gdm,lightdm,sddm}/{packages,settings}.nix` + `components/environments/{gnome,plasma,xfce}/{packages,settings}.nix` deleted. The component loaders (`components/{display-managers,environments}/default.nix`) import only the selected subdirectory's `default.nix`; nothing ever referenced these files, they were born empty in f58d4774, and empty `.nix` files do not parse — any import would be a latent eval error. Audit item `desktop/empty-source-file`.

## [1.0.0] - 2025-12-09

### Added
- Initial release of the Desktop System core module
- Support for multiple desktop environments: Plasma (KDE), GNOME, XFCE
- Multiple display managers: SDDM, GDM, LightDM
- Display server options: Wayland, X11, Hybrid
- Comprehensive theming system with color schemes, cursors, fonts, and icons
- Keyboard layout and options configuration
- D-Bus service integration
- Configuration validation and assertions

### Technical
- Implemented proper MODULE_TEMPLATE structure
- Created semantic directory structure for desktop components
- Added symlink management for centralized config access
- Implemented validation for desktop environment and display manager selection
- Added version tracking with `_version` option

### Desktop Environments
- **Plasma (KDE)**: Modern Qt-based desktop with extensive customization
- **GNOME**: Clean, minimal desktop with GNOME Shell
- **XFCE**: Lightweight, traditional desktop environment

### Display Managers
- **SDDM**: QML-based display manager with themes
- **GDM**: GNOME's display manager
- **LightDM**: Lightweight, configurable display manager

### Display Servers
- **Wayland**: Modern display protocol (recommended)
- **X11**: Traditional X Window System
- **Hybrid**: Support for both Wayland and X11 applications

### Theming System
- **Color Schemes**: Dark/light theme support
- **Cursors**: Mouse cursor themes
- **Fonts**: System font configuration
- **Icons**: Icon theme management

### Configuration
- User configuration via `desktop-config.nix` symlink
- Validation of all component selections
- Keyboard layout integration with localization module
- Environment variables for X11 and Wayland compatibility

### Services
- D-Bus service with broker implementation
- Proper integration with NixOS services

### Documentation
- Added comprehensive README.md with component details
- Created CHANGELOG.md for version tracking
- Semantic directory structure documentation
