# TUI Engine

A core NixOS Control Center module that provides a Terminal User Interface (TUI) engine for creating rich, interactive terminal interfaces. This module is a Go-based **builder/API provider**: it builds per-module Bubble Tea binaries from the engine's runtime plus each module's own TUI Go sources.

## Overview

The TUI Engine module is a **core module** that provides the build plumbing and runtime for NCC's terminal interfaces. It ships no menu/form/table component library — every domain module owns its `ui/tui/` Go files and builds its own isolated TUI binary via `createTuiScript`/`createTuiBinary`/`domainTui` (see [doc/api.md](./doc/api.md)).

## Features

- **Optional Core Module**: Can be enabled/disabled (`enable`, auto off with desktop)
- **Go-Based**: Built with Go (Bubble Tea) for performance
- **Per-Module Isolation**: Each module builds its own TUI binary from its own `ui/tui/*.go`
- **Panel Contract**: list/filter/details/actions/stats panels driven by script commands
- **Module Integration**: Easy integration with other modules via discovery (`getModuleApi`)
- **API Access**: `createTuiScript`, `createTuiBinary`, `domainTui`, `isEnabled`/`disabledHint`

## Documentation

For detailed documentation, see:
- [Architecture](./doc/architecture.md) - System architecture and design decisions
- [Usage Guide](./doc/usage.md) - Detailed usage examples and best practices
- [API Reference](./doc/api.md) - Complete API documentation

## Related Components

- **CLI Formatter**: CLI output formatting
- **CLI Registry**: Command registration
- **Module Manager**: Module management TUI
