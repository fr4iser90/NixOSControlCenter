# CLI Registry - Usage Guide

## Command schema (required)

Before registering commands, follow the canonical schema:

→ [`nixos-control-center/doc/cli-schema.md`](../../nixos-control-center/doc/cli-schema.md)

Checklist:

- [ ] User path is `ncc <domain> [<verb> …]` (domain ≤ 12 chars, **no hyphen**)
- [ ] With `parent`, dispatcher matches only `parent-name` (no bare-name aliases)
- [ ] Help / usage never mention store binaries (`ncc-foo`)
- [ ] `domain` field equals the domain token
- [ ] No legacy alias commands
- [ ] GUI domains: bare `ncc <domain>` opens Qt/PySide6 when available

## Basic Usage

### Registering Commands

Modules register commands via `commands.nix` through the cli-registry API —
obtained via discovery (`getModuleApi`), never via hardcoded `config.core.…`
paths (AGENTS.md laws 1/2):

```nix
# In module/commands.nix
{ config, lib, pkgs, getModuleApi, ... }:

let
  cliRegistry = getModuleApi "cli-registry";
  myCommand = pkgs.writeShellScriptBin "ncc-my-command" ''
    #!/usr/bin/env bash
    echo "hello"
  '';
in {
  config = lib.mkMerge [
    (cliRegistry.registerCommandsFor "my-module" [
      {
        name = "my-command";
        domain = "my-module";
        description = "Module command description";
        category = "module-category";
        script = "${myCommand}/bin/ncc-my-command";
      }
    ])
  ];
}
```

**How registration works** (the real mechanism):

- `commandSets` is an *internal* option (`options.nix`) declared under the
  module's discovered dotted configPath — modules never write it directly,
  and no consumer anywhere reads `config.core.…` for it.
- `registerCommandsFor` (`api.nix`) is a config fragment that writes via
  `lib.setAttrByPath [ configPath "commandSets" moduleName ]` — the path
  comes from module discovery (`metadata.configPath`), not from a literal.
- The root `ncc` dispatcher collects the flattened sets via
  `getRegisteredCommands` (`scripts/main-script.nix:27`; the API itself is
  obtained the same way at `scripts/main-script.nix:5`).
- Real consumers: `nixos/modules/security/ssh-manager/commands.nix:10,129-155`
  and `nixos/modules/system/lock-manager/commands.nix:269`.

Required command fields per `lib/types.nix`: `name`, `description`, `script`
(a store-path string like `"${pkg}/bin/x"` — a bare derivation does not pass
the `path` type check), and `domain`. Everything else has a default.

### User-Defined Commands

The user-facing `commands` option (`options.nix`, default `[]`) is declared
for additional user-defined commands, but is currently **not wired**: the
dispatcher builds the command list exclusively from `commandSets` (registered
via `registerCommandsFor`), and the only external reader of the cli-registry
config (`system-manager/handlers/system-update.nix:26`) binds no field from
it. Declared, not wired — entries added via `commands` do not appear in `ncc`
today (same class as the "Declared, Not Wired" notes in other modules'
usage guides).

## Common Use Cases

### Use Case 1: Module Command Registration

**Scenario**: Register commands from a module
**Configuration**:
```nix
# In module/commands.nix — discovery only, no hardcoded config paths
{ config, lib, pkgs, getModuleApi, ... }:

let
  cliRegistry = getModuleApi "cli-registry";
in {
  config = lib.mkMerge [
    (cliRegistry.registerCommandsFor "my-module" [
      {
        name = "my-command";
        domain = "my-module";
        description = "My module command";
        category = "my-category";
        script = "${myCommand}/bin/ncc-my-command";
      }
    ])
  ];
}
```
**Result**: Command registered and available via `ncc`

### Use Case 2: GUI Domain Registration

**Scenario**: A module also contributes a GUI sidebar entry / Qt page
**Configuration**:
```nix
# Real consumer shape: nixos/modules/security/ssh-manager/commands.nix:120-129
config = lib.mkMerge [
  (cliRegistry.registerGuiDomain "ssh" { … })
  (cliRegistry.registerGuiPage "ssh" ./client/ui/gui)
  (lib.mkIf (cfg.enable or false)
    (cliRegistry.registerCommandsFor "ssh" [ … ]))
];
```
**Result**: Domain appears in the root GUI catalog; rich page lives in the
module (`ui/gui/page.py`), gui-engine only aggregates. Full surface in
[api.md](./api.md).

## Configuration Options

### `commands`

**Type**: `listOf commandType`
**Default**: `[]`
**Description**: Additional user-defined commands
**Status**: declared but not consumed (see *User-Defined Commands* above)

## Advanced Topics

### Command Categories

Categories are automatically derived from registered commands:
- System management
- Module management
- Configuration
- Development
- Custom categories

### Command Discovery

The root dispatcher (`scripts/main-script.nix`) does this automatically at
build time:
- Collects commands from all modules (`getRegisteredCommands` → attrValues of
  `commandSets`, flattened)
- Expands manager `arguments` into `ncc <manager> <verb>` routes
  (`expandManagerArgumentChildren`)
- Provides unified access: the `ncc` entry point plus the GUI catalog (merged
  with `registerGuiDomain` stubs)

## Integration with Other Modules

### Integration with CLI Formatter

Command scripts may format output through the cli-formatter API — likewise via
discovery only:

```nix
# In module/commands.nix
{ config, lib, pkgs, getModuleApi, ... }:

let
  ui = getModuleApi "cli-formatter";
  cliRegistry = getModuleApi "cli-registry";
  myCommand = pkgs.writeShellScriptBin "ncc-my-command" ''
    #!/usr/bin/env bash
    ${ui.text.header "My Command"}
    ${ui.boxes.box "Done"}
  '';
in {
  config = lib.mkMerge [
    (cliRegistry.registerCommandsFor "my-module" [
      {
        name = "my-command";
        domain = "my-module";
        description = "Command with formatted output";
        script = "${myCommand}/bin/ncc-my-command";
      }
    ])
  ];
}
```

`boxes.box` takes a single text argument (`cli-formatter/components/boxes.nix:6`);
`text.header` / `badges.error` etc. are used the same way in the root
dispatcher itself (`scripts/main-script.nix`).

## Troubleshooting

### Common Issues

**Issue**: Command not registered
**Symptoms**: Command not available via `ncc`
**Solution**:
1. Check command registration in `commands.nix` (via
   `getModuleApi "cli-registry"` → `registerCommandsFor`)
2. Verify command structure is correct (required fields per `lib/types.nix`)
3. Check module is loaded
**Prevention**: Follow command registration pattern

**Issue**: Command category wrong
**Symptoms**: Command in wrong category
**Solution**:
1. Check command category in registration
2. Verify category name is correct
3. Check category organization
**Prevention**: Use consistent category names

## Performance Tips

- Register commands efficiently
- Use appropriate categories
- Keep command descriptions clear

## See Also

- [Architecture](./architecture.md) - System architecture
- [API Reference](./api.md) - Complete API documentation
- [README.md](../README.md) - Module overview