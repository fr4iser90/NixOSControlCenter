# TUI Engine - API Reference

## Overview

The TUI engine is a **builder/API provider**: it assembles per-module Bubble
Tea binaries from the engine's `main.go` plus the consuming module's own
`ui/tui/*.go` sources, and wraps them in `ncc-<name>-tui` scripts. The engine
ships no menu/form/table component library — every module keeps its own TUI Go
files (see `doc/architecture.md`).

This page documents only the implemented surface (source of truth: `api.nix`,
`lib/domain-tui.nix`, `config.nix`).

## Accessing the API

Peers only via discovery (law 1) — no direct imports of `api.nix`:

```nix
# Direct API (api.nix exports + getModuleApi injection):
api = getModuleApi "tui-engine";
# → { isEnabled, disabledHint, metadata, fromConfig }

# Builder surface via the module config (assembled in config.nix):
tui = (getModuleApi "tui-engine").fromConfig config;
# → { createTuiScript, createTuiBinary, domainTui, tuiEngineSrc, api, ... }
```

`getModuleApi` injects `metadata` and `fromConfig`
(`config: config."core.management.tui-engine"`) on top of `api.nix`
(`module-manager/lib/module-config.nix`).

## `isEnabled getModuleConfig`

**Source**: `api.nix`. Returns `bool` — whether module TUIs are active.

Logic: `tui-engine.enable` when not `null`; otherwise
`!(desktop.enable)` when `desktop.enable` is set, else `false`.
(`desktop.enable` defaults to `true`, so `enable = null` means TUIs are off
unless desktop is explicitly disabled.)

**Consumers** (21 files, e.g. `lock-manager/commands.nix`):

```nix
tuiOn = (getModuleApi "tui-engine").isEnabled getModuleConfig;
```

## `disabledHint`

**Source**: `api.nix` / `lib/disabled-hint.nix`. A `string` holding a bash
snippet that prints an explanatory message to stderr and exits `1`.
Interpolated as the "off" branch of generated commands:

```nix
tuiOff = (getModuleApi "tui-engine").disabledHint;
# in a writeScriptBin:
#   ${if tuiOn then ''exec ${tuiScript}/bin/ncc-lock-tui'' else tuiOff}
```

## `createTuiBinary { modulePath, moduleName }`

**Source**: `config.nix`. Builds the module's own TUI binary via
`buildGoApplication` (`pname = "${moduleName}-tui"`, `version = "1.0.0"`,
`modules = ./gomod2nix.toml`, `go = pkgs.go`). The binary inside the
derivation is named `tui-engine` — the name comes from the generated go.mod
module path (`core/management/tui-engine`), not from `pname` (same reasoning
as `binaryName` in `createTuiScript`).

- `modulePath` (path, **required**): module root. Must contain `ui/tui/*.go` —
  the build copies the engine's files, removes any `src/tui`, and copies the
  module's Go files into `src/tui/`. **No fallback**: missing `ui/tui/*.go`
  fails the build with an explicit error.
- `moduleName` (string): name prefix for the source derivation.

**Consumer**: `module-manager/ui/tui/module-manager-tui.nix` (then wires its
own `writeScriptBin` around the binary and publishes it as
`moduleManagerTuiScript`).

## `createTuiScript { name, title, getList, getFilter, getDetails, getActions, footer, actionCmd, getStats, layout, staticMenu, modulePath }`

**Source**: `config.nix`. Builds the module binary (via `createTuiBinary`) and
returns a `writeScriptBin "ncc-${name}-tui"` wrapper.

| Parameter     | Kind          | Effect                                                        |
|---------------|---------------|---------------------------------------------------------------|
| `name`        | string        | script/binary name suffix (`ncc-<name>-tui`)                  |
| `title`       | string        | `NCC_TUI_TITLE`                                               |
| `getList`     | script/path   | `NCC_TUI_LIST_CMD` + argv 1 (list panel data, JSON)           |
| `getFilter`   | script/path   | argv 2 (filter panel)                                         |
| `getDetails`  | script/path   | `NCC_TUI_DETAILS_CMD` + argv 3 (details panel)                |
| `getActions`  | script/path   | argv 4 (actions panel)                                        |
| `getStats`    | script/path or `null` | argv 5 (stats panel; `""` when null)               |
| `footer`      | string or `null`     | `NCC_TUI_FOOTER` (unset when null)                  |
| `actionCmd`   | string or `null`     | `NCC_TUI_ACTION_CMD` (unset when null)              |
| `layout`      | string or `null`     | `NCC_TUI_LAYOUT` (unset when null)                  |
| `staticMenu`  | bool          | `NCC_TUI_STATIC_MENU=1` when true                            |
| `modulePath`  | path          | passed to `createTuiBinary` (needs `ui/tui/*.go`)             |

The wrapper accepts `--debug`/`-d` (exports `NCC_TUI_DEBUG=1`), ignores other
arguments, and `exec`s the module binary with the five panel commands as
positional args. The engine installs nothing itself — consumers add the
resulting script to `environment.systemPackages` (e.g.
`ncc-module-manager-tui`).

**Consumer**: `ssh-manager/client/ui/tui/default.nix` (full parameter set,
`layout = "fzf"`, `staticMenu = true`).

## `domainTui` — `{ buildDomainTui, buildRootTui }`

**Source**: `lib/domain-tui.nix`, instantiated in `config.nix` with
`createTuiScript` and `getModuleApi` (cli-registry via discovery).
Both helpers require `ui/tui/{model,view,update}.go` in `modulePath` (any
one present); without them they return a stub script that exits `1`
("This module has no TUI implementation.").

### `buildDomainTui { name, title, domain, footer, extraInfo, statsContent, commands, layout, modulePath }`

Generates the five panel scripts (list items as JSON, filter/details/actions/
stats text) and calls `createTuiScript` with
`actionCmd = "ncc <domain> {name}"`, `staticMenu = false`.

- `commands`: list of cli-registry command attrsets
  (`name`, `description`/`shortHelp`, `parent`/`domain`, `category`), mapped
  to `{ name, description, status, category, path }` items.
- `statsContent`: string or `null` (stats panel body).

**Consumers**: `lock-manager`, `vm`, `system-manager`, `network`, `user`,
`desktop` (each `ui/tui/default.nix` or `ui/tui/domain.nix`), typically fed by
`(getModuleApi "cli-registry").getCommandsByDomain config "<domain>"`.

### `buildRootTui { name, title, footer, layout, modulePath }`

Same wiring, but the list panel is built from
`(getModuleApi "cli-registry").getDomains config` (one item per domain) and
`actionCmd = "ncc {name}"`.

**Consumer**: `cli-registry/ui/tui/default.nix` (root `ncc` TUI).

## `tuiEngineSrc`

**Source**: `config.nix`. Derivation containing the engine's own files plus a
generated `go.mod` (dependency set pinned in `goModContent`). Building block
of `createTuiBinary`; no external consumers. Exposed on the config attrset
for introspection.

## Internal builder plumbing (config attrset)

`buildGoApplication`, `gomod2nix`, `writeScriptBin`, `installShellFiles`
(`type = anything`, `internal = true` in `options.nix`) — build-time helpers
injected by the module system, consumed by `config.nix`/`lib/domain-tui.nix`.
`moduleManagerTuiScript` is an internal option (default `null`) that
module-manager fills when the TUI is enabled
(`moduleManagerTuiScript = <script>` under the tui-engine config path).

## Go side (runtime contract)

`main.go` (package `main`) imports `core/management/tui-engine/src/tui` —
that package is supplied **by the consuming module** at build time
(`createTuiBinary` merges `ui/tui/*.go` into `src/tui/`). Runtime:

```
tui-engine <getListCmd> <getFilterCmd> <getDetailsCmd> <getActionsCmd> [getStatsCmd]
```

Each command is executed via `bash -c`; the list command prints JSON that the
module's own `tui.ModuleItem` type unmarshals (the engine's `domainTui`
helpers emit items of `{ name, description, status, category, path }`).
Panels are driven by the `NCC_TUI_*` environment variables listed above.

## See Also

- [Architecture](./architecture.md) - System architecture
- [Usage Guide](./usage.md) - Usage examples (real consumers)
- [README.md](../README.md) - Module overview