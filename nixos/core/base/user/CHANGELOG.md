# Changelog

All notable changes to the User System module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed
- `ncc user create|set|delete` no longer lowercases the account name. NixOS
  usernames are case-sensitive; a capital-initial account previously failed
  with "user not found" because the CLI forced lowercase. Names now pass
  through unchanged.

### Added
- Per-user `linger` option (bool): overrides the role default (`roleLingering`: virtualization = true, all others = false). Settable in `systemConfig/core/base/user/config.nix` (`users.<name>.linger`) or via `ncc user create|set <name> --linger true|false` / AI tools `domain.user.create|set`. Needed because NixOS' boot service `linger-users` syncs `/var/lib/systemd/linger` with the declared list and removes undeclared flags on every boot — a manually enabled linger does not survive a reboot. `ncc user list|show` report the stored value (`auto` = role default).

### Removed
- TUI wrapper `ui/tui/default.nix` removed together with its `commands.nix` import: the module now has an explicit No-TUI contract (`ncc user --tui` → exit 2, "user has no TUI; use: ncc user --gui"), matching `hyprland`/`hardware`/`packages`. The wrapper had no Go sources (`ui/tui/*.go`), so tui-engine resolved it to an `exit 1` stub — dead code, not parity; the 8 CLI verbs (list/show/whoami/create/set/delete) plus the GUI page already cover the domain. Documented in `doc/cli.md` ("Surface ownership"). This supersedes the unreleased Wave-7 `modulePath` depth fix for the same wrapper.

## [1.0.0] - 2025-12-09

### Added
- Initial release of the User System core module
- Role-based user account management (admin, restricted-admin, virtualization, guest)
- Automatic group assignment based on user roles
- Dynamic sudo configuration with role-specific permissions
- Password management integration with secure hashed password storage
- Shell integration with automatic system-wide shell activation
- TTY auto-login support for restricted-admin users
- User lingering configuration for systemd user services
- Symlink management for user configuration

### Technical
- Implemented proper MODULE_TEMPLATE structure
- Created modular role-based access control system
- Added symlink management for centralized config access
- Implemented secure password handling with activation scripts
- Added version tracking with `_version` option

### User Roles
- **Admin**: Full system access with passwordless sudo
- **Restricted Admin**: Limited admin access with password prompts and auto-login capability
- **Virtualization**: Specialized for Docker/Podman/VM management with limited sudo
- **Guest**: Basic network access only

### Security Features
- **Password Security**: Hashed password files with proper permissions
- **Sudo Rules**: Role-specific sudo permissions and restrictions
- **Group Management**: Minimal privilege groups based on user roles
- **File Permissions**: Secure activation scripts for password management

### Shell Integration
- **Multi-Shell Support**: Automatic activation of bash, fish, zsh, and other shells
- **System-Level Configuration**: Shells enabled system-wide when used by users
- **User Preferences**: Individual shell configuration per user

### System Integration
- **TTY Auto-Login**: Configurable automatic login for specific users
- **Systemd Lingering**: User service persistence for virtualization role
- **Group Creation**: Dynamic group management for all users
- **Sudo Configuration**: Comprehensive sudo rules based on user roles

### Configuration Options
- **Role Assignment**: Flexible role-based user configuration
- **Shell Selection**: User-specific default shell configuration
- **Auto-Login**: TTY auto-login for restricted-admin users
- **Password Management**: Secure password file handling

### Documentation
- Added comprehensive README.md with role descriptions and configuration examples
- Created CHANGELOG.md for version tracking
- Included security considerations and troubleshooting guides

### Architecture
- **Role-Driven**: User permissions and capabilities based on roles
- **Security-First**: Least privilege access control and secure password handling
- **Modular Design**: Separate components for user management aspects
- **Integration**: Works seamlessly with password-manager and system configuration
