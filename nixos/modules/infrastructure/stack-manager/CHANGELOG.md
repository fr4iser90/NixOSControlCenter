# Changelog

All notable changes to the Homelab Manager feature module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Container health watch (`stack-manager.watch`): a user service polls Docker for per-container state and healthcheck status, notifies only on transitions (unhealthy/stopped/daemon-down and recovery), and shows a tray icon (green/yellow/red) whose click opens the Stacks GUI. `ncc stacks status` and its `--json` output now carry per-container health (name, state, health, restarts) plus an `unhealthy` name list; `ncc-stacks-health-watch --once` runs a one-shot check for scripts. The service wrapper puts the Docker CLI and the system profile on PATH explicitly — NixOS user units otherwise get a minimal reproducible PATH, which made every poll report a false daemon-down. Stable `created` containers (never started, e.g. leftover `docker create` runs) are treated like stopped ones instead of paging forever, and the tray status line honors the saved baseline.
- `stack-manager.watch.hosts`: remote Docker hosts (`user@host`) are polled over non-interactive SSH on the same interval; tray, notifications and `--once` cover the local host plus the configured targets, remote lines carry their host label, and the state cache migrates from the flat v1 shape. A host without a baseline records one on its first poll and reports *Recording baseline* (yellow) instead of a problem verdict; daemon unreachability still counts as a problem.
- The tray right-click menu lists every compose stack per host (local plus `watch.hosts`), grouped by host with problem stacks first; each line carries the stack's Traefik domains and a verdict (`✓ … healthy (n/n)`, `✗ … unhealthy: name (state)`, `○ … stopped`). Stack grouping and domains are derived from container labels added to the Docker inspect payload.
- One-shot job declaration for the health watch: containers labeled `com.ncc.health.oneoff=true` that exit with code 0 are reported as *finished* (one normal notification per transition, tray stays green, a stack of finished jobs shows `○ … finished (n)`) instead of a stopped problem; a labeled job exiting non-zero pages critically as `JOB FAILED (exit N)`. Undeclared containers keep the classic exit=stopped behavior, and stopped containers now carry their exit code. The Docker inspect payload gained the exit code; 4/5-field payloads from older watchers still parse.
- Tray menu filtering and reachability for the health watch: `stack-manager.watch.show` (`all`/`running`/`problems`, overridable by the user config layer) narrows the tray stack menu without silencing notifications; stack lines now carry published ports (`localhost:8080` for loopback binds) when a stack has no Traefik domains; the Docker inspect payload carries port bindings (7th field, older payloads still parse). The Stacks GUI gains a **Watch settings…** dialog that edits enable/notify/tray/interval/hosts/show in the user config layer — the tray applies it on its next poll.
- `ncc stacks status --json` overview (docker, swarm, domain, email, virt user)
- `ncc stacks list-containers` / `list-ports` / `list-domains` for inventory
- Homelab Domain GUI: overview form + containers, ports, domains, stacks lists

## [2.0.0] - 2026-08-20

Module renamed from `homelab-manager` to `stack-manager` (cross-module rename
migration `plan-homelab-rename-v1`, commit `49e2b85f`); scope broadened from
homelab-only management to homelab + compute catalog profiles. `_version`
moved `1.0.0` → `2.0.0`. This heading was missing until this changelog
repair: the rename commit carried the changelog over unchanged.

### Changed
- Options: added `catalog` (external stack catalog repo: `repoUrl` / `ref` /
  `installRoot`) and `profiles` (catalog profiles managed on the host);
  `stacks` is kept as legacy/advanced explicit entries; the `swarm` option
  description now notes that compute profiles never use Swarm.
- CLI: new `ncc stacks` command family — `status [--json]`, `fetch`, `init`
  (init-homelab / init-compute via `--profile`), `ops`, `swarm`,
  `list-stacks` / `list-containers` / `list-ports` / `list-domains`, `--gui`,
  `manager` (TUI). `ncc homelab` existed as an alias at release time; it was
  removed three days later in `3f3f3d80` (2026-08-23, "removed legacy
  aliases") — there is no alias today (see `doc/cli.md`).
- Handlers: `homelab-create` / `homelab-fetch` replaced by `stacks-create` /
  `stacks-fetch`; the `homelab-delete`, `homelab-status` and `homelab-update`
  handlers were removed; `lib/homelab-utils` became `lib/stacks-utils`;
  `commands.nix` and `config.nix` were rewritten around the catalog/profile
  model.

## [1.0.0] - 2025-12-09

### Added
- Initial release of the Homelab Manager feature module
- Docker-based homelab environment management
- Support for both single-server and Docker Swarm modes
- Docker Compose stack configuration and management
- User-based Docker access control (virtualization vs admin roles)
- Symlink management for user configuration
- Command-line tools for homelab operations

### Technical
- Implemented proper MODULE_TEMPLATE structure
- Created comprehensive Docker and container management
- Added symlink management for centralized config access
- Implemented user role-based access control
- Added version tracking with `_version` option

### Docker Integration
- **Single-Server Mode**: Individual Docker host management
- **Swarm Mode**: Multi-node Docker Swarm support (manager/worker)
- **User Access Control**: Role-based Docker permissions
- **Stack Management**: Docker Compose stack deployment

### Command-Line Tools
- **homelab-create**: Create homelab environments
- **homelab-fetch**: Fetch stack definitions and configurations
- **homelab-minimize**: Convert desktop to server configuration
- **homelab-status**: Display homelab status (planned)
- **homelab-update**: Update stacks and configurations (planned)
- **homelab-delete**: Remove homelab environments (planned)

### User Role Integration
- **Virtualization Users**: Preferred for Docker/Swarm operations
- **Admin Users**: Fallback for single-server mode (not Swarm)
- **Automatic Detection**: Smart user role selection based on configuration
- **Security**: Proper permission management and access control

### Configuration Features
- **Stack Definitions**: Docker Compose stack configurations
- **Environment Variables**: Support for .env files
- **Swarm Configuration**: Manager/worker node specification
- **Service Dependencies**: Automatic Docker and git installation

### System Integration
- **Activation Scripts**: Symlink management during system activation
- **Package Management**: Automatic Docker and tool installation
- **User Permissions**: Proper group assignments for Docker access
- **Command Registration**: Integration with command-center

### Documentation
- Added comprehensive README.md with usage examples
- Created CHANGELOG.md for version tracking
- Included configuration examples and command descriptions

### Architecture
- **Modular Design**: Separate scripts for different operations
- **Role-Based Security**: User permission management
- **Swarm-Aware**: Context-sensitive configuration based on Swarm mode
- **Extensible**: Easy addition of new homelab features and stacks
