# NixOS Control Center

A core NixOS Control Center module that provides the main control center interface and command orchestration. This module is the entry point for all NixOS Control Center operations.

## Overview

The NixOS Control Center (NCC) module is a **core module** that is always active and provides the main CLI interface for the NixOS Control Center. It orchestrates commands, provides the main `ncc` command, and integrates all modules into a unified control center.

## Features

- **Always Active**: Core module, no enable option needed
- **Main CLI**: Provides the `ncc` command
- **Command Orchestration**: Orchestrates commands from all modules
- **Dangerous Operations**: Warning system for dangerous commands
- **API Facet**: internal `api` option re-exporting the `cli-formatter` /
  `cli-registry` peer APIs (`formatter` / `registry` / `format`) — see
  [API Reference](./doc/api.md); peers normally call `getModuleApi` on the
  owning module directly
- **Integration**: Integrates all modules into unified interface

## Documentation

For detailed documentation, see:
- [Master rollout plan](./doc/todo.md) - CLI schema rollout, GUIs, gui-engine merge plan
- [CLI Schema](./doc/cli-schema.md) - Canonical `ncc` naming, domains, aliases, UI policy
- [GUI Architecture](./doc/gui-architecture.md) - Desktop UI direction (Qt/PySide6)
- [Architecture](./doc/architecture.md) - System architecture and design decisions
- [Usage Guide](./doc/usage.md) - Detailed usage examples and best practices
- [API Reference](./doc/api.md) - The module's actual (small) API surface
- [CLI contract](./doc/cli.md) - Command output / formatter standards

## Related Components

- **CLI Registry**: Command registration
- **CLI Formatter**: Command output formatting
- **All Modules**: Integrates all modules
