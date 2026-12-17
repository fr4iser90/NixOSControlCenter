# CLI Registry - API Reference

## Overview

cli-registry is the NCC command / GUI catalog. Domain modules register CLI
commands and GUI domains/pages/envs here; the root `ncc` dispatcher
(`scripts/main-script.nix`) and `ncc-gui` / `ncc-domain-gui` (gui-engine) are
assembled from these registrations.

All `register*` functions are **config fragments** — they return
`lib.setAttrByPath` expressions, not imperative side effects. Consumers embed
them in the module's `config = lib.mkMerge [ … ]`:

```nix
# Real consumer: nixos/modules/security/ssh-manager/commands.nix:120-129
config = lib.mkMerge [
  (cliRegistry.registerGuiDomain "ssh" { … })
  (cliRegistry.registerGuiPage "ssh" ./client/ui/gui)
  (lib.mkIf (cfg.enable or false)
    (cliRegistry.registerCommandsFor "ssh" [ … ]))
];
```

## Accessing the API

```nix
# Discovery only — never hardcode config paths (AGENTS.md laws 1/2)
api = getModuleApi "cli-registry";
```

`getModuleApi` resolves the module through discovery and imports its
`api.nix` — the same attrset `config.nix` sets as the internal
`${configPath}.api` facet — then adds the two generic injections every module
receives: `metadata` and `fromConfig`
(`nixos/core/management/module-manager/lib/module-config.nix:92-110`). The
root module obtains it exactly this way:
`nixos/core/management/nixos-control-center/config.nix:6-7`.

## Registration functions

### `registerCommandsFor moduleName commands`

Register CLI commands for a module (stored under `commandSets.<moduleName>`).
Top-level commands (no `parent`) automatically appear in the root GUI catalog.

```nix
# Shape from a real consumer: nixos/modules/security/ssh-manager/commands.nix:129-155
cliRegistry.registerCommandsFor "ssh" [
  {
    name = "ssh";
    domain = "ssh";
    type = "manager";
    description = "SSH client and server management";
    category = "security";
    script = "${sshEntry}/bin/ncc-ssh";
    shortHelp = "ssh - SSH management";
    longHelp = "ncc ssh status|temp-open|force-open|grant-access|lockdown|…";
  }
  {
    name = "status";
    parent = "ssh";        # child → `ncc ssh status`, not a root command
    domain = "ssh";
    description = "Show SSH server status";
    category = "security";
    script = "${sshStatusScript}/bin/ncc-ssh-status";
    shortHelp = "status - Show SSH server status";
    longHelp = "ncc ssh status";
  }
]
```

**Manager `arguments`:** for a top-level `type = "manager"`, non-flag entries in
`arguments` (e.g. `"companion"`, `"tray"`) are expanded by the dispatcher into
`ncc <manager> <verb>` routes that call the manager script with the verb as
argv[0] (`lib/utils.nix:14` `expandManagerArgumentChildren`, wired in
`scripts/main-script.nix:30-31`). Prefer explicit `parent =` children when the
verb has its own script (packages/system). Use `arguments` when one binary
handles all verbs (`ncc ai …`, `ncc chronicle …`).

### `registerGuiDomain id attrs`

Optional sidebar stub (useful when the module is disabled and has no commands
yet). Attr defaults (see `api.nix`): `label` (default: `id`), `description`
(default `""`), `enabled` (default `false`), `group` (`"core"` | `"features"`,
default `"features"`), `alwaysVisible` (default `group == "core"`; `true` keeps
the domain in the nav with an Off badge when `enabled = false`).

```nix
# Real consumer: nixos/core/base/hyprland/commands.nix:190-197
cliRegistry.registerGuiDomain "hyprland" {
  label = "Hyprland";
  description = "Hall of Fame rices and wallpapers";
  enabled = hyprlandDesktopActive;
  group = "core";
  alwaysVisible = false;
}
```

### `registerGuiPage id pageDir`

Rich Qt page lives in the module (`ui/gui/page.py`); gui-engine only
aggregates. `pageDir` must contain `page.py` exporting `create_page()`
and/or `Page`.

```nix
# Real consumers: nixos/core/base/hyprland/commands.nix:198,
# nixos/core/base/desktop/commands.nix:85 (+ ~12 more modules)
cliRegistry.registerGuiPage "hyprland" ./ui/gui
```

### `registerGuiEnv id attrs`

Bake-time env exports for `ncc-gui` / `ncc-domain-gui` (JSON catalogs, bins).
gui-engine flattens and exports without hardwiring peer module paths. Values
are store paths / absolute strings — never peer module paths inside
gui-engine. Domain pages must load catalogs from these env vars only — never
`nix-instantiate` in the GUI hot path.

```nix
# Real consumer: nixos/core/base/hyprland/commands.nix:200-203
cliRegistry.registerGuiEnv "hyprland" {
  NCC_HYPRLAND_CATALOG = "${hyprlandGui.catalogFile}";
  NCC_HYPRLAND_BIN = "${hyprlandCli}/bin/ncc-hyprland";
}
```

### `registerGuiPython id attrs`

Python payload for a `registerGuiPage` domain: `{ root, env ?, fingerprint ? }`.
`root` is a built store dir whose children are importable packages; gui-engine
stages them and exports env without naming any of them. Register it in the
same condition as `registerGuiPage`, or the page falls back when its imports
are absent.

```nix
# Real consumer: nixos/modules/specialized/ncc-assistant/commands.nix:108-112
cliRegistry.registerGuiPython "ai" {
  root = pkg.guiPythonRoot;
  env = pkg.guiEnv;
  fingerprint = pkg.guiFingerprint;
}
```

## Query functions

All query functions take the `systemConfig` attrset as first argument (pure
reads — no registration side effects).

| Function | Signature | Returns |
|----------|-----------|---------|
| `getRegisteredCommands` | `config → [cmd]` | flattened list of all registered commands (`commandSets` attrValues, concatLists) |
| `getCommandsByDomain` | `config → domain: String → [cmd]` | commands with `domain = domain` |
| `getDomains` | `config → [String]` | sorted unique domains, `"unknown"` filtered out |
| `getSubcommands` | `config → parentName: String → [cmd]` | commands with `parent = parentName` |
| `getTopLevelCommands` | `config → domain: String → [cmd]` | commands with `parent = null` **within** `domain` (two args!) |
| `getPublicCommands` | `config → [cmd]` | all commands with `internal = true` removed |

The root dispatcher uses exactly these: `getRegisteredCommands` +
`expandManagerArgumentChildren` (`scripts/main-script.nix:27-31`).

## Read-side attrs

| Function | Signature | Returns |
|----------|-----------|---------|
| `guiDomains` | `config → attrset` | registered GUI domain stubs (`{}` if none) |
| `guiPages` | `config → attrset` | `{ id = { path = …; }; }` (`{}` if none) |
| `guiEnvs` | `config → attrset` | `{ id = { VAR = …; }; }` (`{}` if none) |
| `guiPython` | `config → attrset` | `{ id = { root, env?, fingerprint? }; }` (`{}` if none) |
| `flatGuiEnvs` | `config → attrset` | `guiEnvs` flattened `{ domain = { VAR }; … }` → `{ VAR = …; }` for launcher export |
| `fromConfig` | `config → attrset` | `config.${configPath}` — the module's dotted config key (injected by `getModuleApi`) |

Plus the generic injection `metadata` (discovery record of this module:
`name`, `path`, `configPath`, …).

## See Also

- [Architecture](./architecture.md) - System architecture
- [Usage Guide](./usage.md) - Usage examples
- [README.md](../README.md) - Module overview
- [CLI Schema](../../nixos-control-center/doc/cli-schema.md) - Naming + GUI catalog rules