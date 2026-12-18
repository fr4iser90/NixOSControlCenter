# TUI Engine - Usage Guide

## Basic Usage

### Enabling the Module

The TUI engine is an optional core module. Real option path and semantics
(`options.nix`):

- **Path**: `systemConfig.core.management.tui-engine.enable`
- **Type**: `nullOr bool`
- **Default**: `null` — auto: TUIs are **disabled when desktop is enabled**
  (`desktop.enable` defaults to `true`), **enabled when desktop is explicitly
  disabled** (headless). `desktop.enable` unset also means disabled.
- **Explicit override**:

```nix
# systemConfig
core.management.tui-engine.enable = true;   # force TUIs on
# core.management.tui-engine.enable = false;  # force TUIs off
```

The auto rule is implemented by `isEnabled` (`api.nix`): `enable` when set,
otherwise `!(desktop.enable)`.

### How Modules Consume the Engine

Peers only via discovery (law 1). The canonical gating pattern
(`lock-manager/commands.nix`):

```nix
{ config, lib, pkgs, getModuleApi, getModuleConfig, ... }:

let
  tuiOn = (getModuleApi "tui-engine").isEnabled getModuleConfig;
  tuiOff = (getModuleApi "tui-engine").disabledHint;

  lockTui =
    if tuiOn
    then (import ./ui/tui/default.nix { inherit config lib pkgs getModuleApi getModuleConfig systemConfig moduleConfig; }).tuiScript
    else null;

  lockEntry = pkgs.writeShellScriptBin "ncc-lock-entry" ''
    # ...
    tui) ${if tuiOn then ''exec ${lockTui}/bin/ncc-lock-tui'' else tuiOff} ;;
    # ...
  '';
in { ... }
```

## Common Use Cases (real consumers in this repo)

### Use Case 1: Domain TUI from CLI Registry commands

**Scenario**: interactive list/details/actions TUI for one command domain
**Pattern**: `(getModuleApi "tui-engine").fromConfig config` →
`domainTui.buildDomainTui` (`system-manager/ui/tui/domain.nix`):

```nix
# in system-manager/ui/tui/domain.nix (abridged)
let
  cliRegistry = getModuleApi "cli-registry";
  tuiEngine = (getModuleApi "tui-engine").fromConfig config;
  modulePath = ../..;   # module root — needs ui/tui/*.go

  systemTui = tuiEngine.domainTui.buildDomainTui {
    name = "system";
    title = "🛠️ System Manager";
    domain = "system";
    footer = "ncc system <action> • q to quit";
    extraInfo = "Includes build, update, report, migrate-config.";
    statsContent = ''
System:
- Actions: build, update, report
- Config: migrate-config, validate-config
    '';
    commands = lib.filter (cmd: !(cmd.internal or false))
      (cliRegistry.getCommandsByDomain config "system");
    layout = null;
    modulePath = modulePath;
  };
in { tuiScript = systemTui; }
```

Same helper with `buildRootTui { name, title, footer, layout, modulePath }`
builds the root domain TUI from `cli-registry`'s domains
(`cli-registry/ui/tui/default.nix`).

**Requirement**: the module must own `ui/tui/*.go` Go files. Without them the
build fails (`createTuiBinary`, explicit error) or the helper returns a stub
that exits `1`.

### Use Case 2: Full control via `createTuiScript`

**Scenario**: custom panels, layout, static menu
**Pattern**: `ssh-manager/client/ui/tui/default.nix` (abridged):

```nix
let
  tuiEngine = (getModuleApi "tui-engine").fromConfig config;
in
  tuiEngine.createTuiScript {
    name = "ssh-client";
    title = "🔐 SSH Client Manager";
    getList = listScript;        # JSON array of items
    getFilter = filterScript;
    getDetails = detailsScript;
    getActions = actionsScript;
    getStats = statsScript;      # or null
    footer = "enter connect • ctrl-x delete • q quit";
    actionCmd = "ncc ssh client {action} {arg:ip} {arg:user}";
    layout = "fzf";
    staticMenu = true;
    modulePath = ../..;          # module root with ui/tui/*.go
  }
```

Result: a `ncc-ssh-client-tui` script (add it to
`environment.systemPackages` in your module — the engine installs nothing).

### Use Case 3: Custom binary wiring via `createTuiBinary`

**Scenario**: build the module binary directly and wrap it yourself
**Pattern**: `module-manager/ui/tui/module-manager-tui.nix` (binary name
abridged — see note below):

```nix
let
  tuiNix = (getModuleApi "tui-engine").fromConfig config;
  bubbleTeaBinary = tuiNix.createTuiBinary {
    modulePath = ../..;
    moduleName = "module-manager";
  };
in pkgs.writeScriptBin "ncc-module-manager-tui" ''
  #!${pkgs.bash}/bin/bash
  exec ${bubbleTeaBinary}/bin/tui-engine \
    "${getListScript}" "${getFilterScript}" "${getDetailsScript}" "${getActionsScript}"
''
```

**Note**: the produced binary is named `tui-engine` (the name comes from the
generated go.mod module path `core/management/tui-engine`, not from `pname`
— same reasoning as `createTuiScript` in `config.nix`).

## Configuration Options

### `enable`

**Type**: `nullOr bool`
**Default**: `null` (auto — see "Enabling the Module" above)
**Description**: Build and register NCC Bubble Tea TUIs.
**Example**:
```nix
# systemConfig
core.management.tui-engine.enable = true;
```

### `tuiBinary` (internal — declared, not wired)

`tuiBinary` is an internal option that is **declared but never set or read**.
TUI binaries are built directly by `createTuiBinary` / `createTuiScript`
(config.nix) and executed as `${moduleBinary}/bin/tui-engine` — the binary
name comes from the Go module name, not from this option. It is a leftover
of an earlier design in which the engine shipped one central binary; removal
is an open owner decision (removing a declared option is a breaking change).

## Advanced Topics

### Installed commands

The engine itself installs no binaries. Each consuming module wraps the built
script and adds it to `environment.systemPackages`, e.g.
`ncc-module-manager-tui` (module-manager), `ncc-lock-tui` (lock-manager, via
`ncc lock --tui`). Run them directly or through the domain entry points
(`ncc <domain> --tui`).

### Go Integration

The TUI engine:
- Uses Go (Bubble Tea) for the TUI runtime
- Builds per-module binaries via `buildGoApplication` + `gomod2nix.toml`
  (dependency set pinned; the `go.mod` at module root is reference/dev —
  `config.nix` generates the build `go.mod`)
- Merges the engine's `main.go` with the module's `ui/tui/*.go` at build time

## Integration with Other Modules

There is no direct tui-engine ↔ cli-formatter coupling. Both are independent
module APIs consumed via `getModuleApi` — a module may use both side by side
(`lock-manager/commands.nix` uses `cli-formatter` for CLI output and
`tui-engine` for the TUI branch of the same command). The tui-engine itself
consumes **cli-registry** (via `getModuleApi "cli-registry"` in
`lib/domain-tui.nix`) to derive list items from registered domains/commands.

The cli-formatter API surface (`cli-formatter/api.nix`): `colors`, `text`,
`layout`, `lists`, `tables`, `progress`, `boxes`, `prompts`, `spinners`,
`fzf`, `menus`, `tui`, `messages`, `badges` — plus the injected `metadata`
and `fromConfig`. See `nixos/core/management/cli-formatter/` for details.

## Troubleshooting

### Common Issues

**Issue**: TUI not working / `ncc <domain> --tui` prints the hint
**Symptoms**: command exits with "NCC TUI is not installed on this system."
**Solution**:
1. Check `systemConfig.core.management.tui-engine.enable` — `null` (default)
   means **off** while desktop is enabled; set `true` to force on.
2. Verify the module owns `ui/tui/*.go` Go files — without them there is no
   binary to run.
3. Check the module adds its `ncc-<name>-tui` script to
   `environment.systemPackages`.
**Prevention**: keep `enable` explicit on headless hosts.

**Issue**: Go build failing
**Symptoms**: "ERROR: Module … has no TUI Go files at …/ui/tui/"
**Solution**:
1. Add the module's own TUI Go files under `ui/tui/` (`model.go`, `view.go`,
   `update.go` — the engine's `createTuiBinary` has no fallback).
2. Check dependency pins in `gomod2nix.toml` (used by `buildGoApplication`).
**Prevention**: every module that uses the TUI engine owns its TUI sources.

## Performance Tips

- Use TUI components efficiently
- Cache TUI rendering when possible
- Optimize Go application performance

## See Also

- [Architecture](./architecture.md) - System architecture
- [API Reference](./api.md) - Complete API documentation
- [README.md](../README.md) - Module overview