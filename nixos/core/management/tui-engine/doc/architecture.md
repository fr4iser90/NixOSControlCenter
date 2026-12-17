# TUI Engine - Architecture

## Overview

High-level architecture description of the TUI Engine module.

## Components

### Module Structure

```
tui-engine/
├── README.md                    # Module overview
├── CHANGELOG.md                 # Version history
├── default.nix                  # Main module entry point (imports options + config)
├── options.nix                  # enable + internal builder options
├── config.nix                   # Builders: createTuiScript/createTuiBinary, apiValue
├── api.nix                      # isEnabled / disabledHint (via getModuleApi)
├── builders.nix                 # buildTUIApp helper (currently unreferenced)
├── template-config.nix          # Default: enable = null (auto)
├── lib/
│   ├── domain-tui.nix           # buildDomainTui / buildRootTui
│   └── disabled-hint.nix        # disabledHint bash snippet
├── main.go                      # Bubble Tea entry point (merged with module Go files)
├── go.mod                       # Reference/dev only — build uses the generated go.mod
├── gomod2nix.toml               # Pinned Go dependencies (used by buildGoApplication)
├── ai/                          # Assistant manifest + domain pack
└── doc/                         # This documentation
```

### Runtime Shape

The engine is a **builder/API provider**, not a component library
(design pivot 2026-02-28/03-01, `fddff333`/`513151a1` — see CHANGELOG):

- **Per-module binaries**: `createTuiBinary` merges the engine's `main.go`
  with the consuming module's own `ui/tui/*.go` (copied into `src/tui/`) and
  builds one isolated Bubble Tea binary per module. No shared TUI base, no
  fallback — a module without `ui/tui/*.go` fails the build.
- **Panel contract**: `createTuiScript` wraps the binary in an
  `ncc-<name>-tui` script. The binary receives five panel commands
  (list/filter/details/actions/stats) as argv and renders a terminal UI from
  their output (list data as JSON) plus the `NCC_TUI_*` environment
  variables (title, footer, action command, layout, static menu, debug).
- **Domain helpers**: `lib/domain-tui.nix` generates the panel scripts from
  cli-registry data (`buildDomainTui` for one command domain, `buildRootTui`
  for the domain root).

## Design Decisions

### Decision 1: Go-Based Implementation

**Context**: Need high-performance TUI framework
**Decision**: Use Go (Bubble Tea) for TUI implementation
**Rationale**: High performance, good terminal libraries, easy integration
**Alternatives**: Python/Node.js (rejected - slower, more dependencies)

### Decision 2: Nix Integration

**Context**: Need to integrate with Nix build system
**Decision**: Use gomod2nix for Go dependency management
**Rationale**: Proper Nix integration, reproducible builds
**Trade-offs**: More complex build, but better integration

### Decision 3: Per-Module Isolation

**Context**: Earlier designs shipped one central engine binary and template
system (`templates."5panel"` era); modules could not shape their own UI.
**Decision**: The engine provides build plumbing only; every domain module
owns its `ui/tui/` Go sources and builds its own binary via
`createTuiScript`/`createTuiBinary`.
**Rationale**: Modules stay isolated and free in their UI choices; the engine
stays a thin, testable builder.

## Data Flow

```
Module (ui/tui/*.go + panel scripts)
  → createTuiScript/createTuiBinary (nix build)
    → per-module Bubble Tea binary (tui-engine)
      → at runtime: executes list/filter/details/actions/stats commands
        → renders panels in the terminal
```

## Dependencies

### Internal Dependencies
- `core.management.cli-registry` - domain/command data for `domainTui`
  (via `getModuleApi "cli-registry"`, `lib/domain-tui.nix`)

### External Dependencies
- `nixpkgs` - Go compiler (`pkgs.go`), `buildGoApplication` (gomod2nix
  overlay, injected via `nixos/flake.nix`), `writeScriptBin`
- `gomod2nix.toml` - pinned Go module dependencies

## Extension Points

How other modules use this module:
- Provide `ui/tui/*.go` (model/view/update) in your module and call
  `domainTui.buildDomainTui` / `buildRootTui`, or `createTuiScript` for full
  control, or `createTuiBinary` + your own wrapper
- Gate your commands with `isEnabled` / `disabledHint`
- The engine API itself is extended only via `config.nix`/`api.nix` changes
  in this module (law 7: version + migration if hosts are affected)

## Performance Considerations

- Go/Bubble Tea performance for TUI rendering
- Panel commands are executed per interaction — keep them cheap
- Efficient terminal updates via Bubble Tea's runtime

## Security Considerations

- Panel commands run via `bash -c` — they are Nix-built store paths, not user
  input
- `actionCmd` templates are filled by the module, not by TUI input