# NixOS Control Center - API Reference

## Overview

The NCC root module exposes **no** command-execution or component API. Its
API surface is small and deliberate:

- `api.nix` — what `getModuleApi "nixos-control-center"` imports — is a
  **pure stub** (`{}`). Callers receive only the generic injections every
  module gets from discovery: `metadata` and `fromConfig`.
- The only module-specific surface is an **internal config facet** assembled
  in `config.nix`: a re-export of the two peer APIs this module itself uses —
  `formatter`, `registry`, and the alias `format`.

Command registration does **not** run through this module. The root `ncc` CLI
is assembled by `cli-registry` from each domain module's
`registerCommandsFor`; this module only ships the standalone privileged
helpers (`ncc-priv`, `ncc-priv-run`, `ncc-priv-security-tests`). See
[cli.md](./cli.md).

## Accessing the API

```nix
# Build-time discovery helper — never hardcode config paths (AGENTS.md laws)
api = getModuleApi "nixos-control-center";
# → { metadata, fromConfig } only: api.nix is an empty stub.
```

The functions behind the facet live in the peer modules. This module's own
`config.nix` obtains them exactly this way:

```nix
formatter = getModuleApi "cli-formatter";
registry  = getModuleApi "cli-registry";
```

Peers that need formatting or registration should call `getModuleApi` on the
owning module directly — the internal facet adds no behavior of its own.

## Facet contents

`config.nix` sets the internal option `${configPath}.api` (declared in
`options.nix`, `internal = true`) to:

| Attribute   | Value                         | Real function home |
|-------------|-------------------------------|--------------------|
| `formatter` | `getModuleApi "cli-formatter"` | [cli-formatter API](../../cli-formatter/doc/api.md) — top-level attrs: `colors`, `text`, `layout`, `lists`, `tables`, `progress`, `boxes`, `prompts`, `spinners`, `fzf`, `menus`, `tui`, `messages`, `badges` |
| `registry`  | `getModuleApi "cli-registry"`  | [cli-registry API](../../cli-registry/doc/api.md) — `registerCommandsFor`, `registerGuiDomain`, `registerGuiPage`, `registerGuiEnv`, `registerGuiPython`, `getRegisteredCommands`, `getCommandsByDomain`, `getDomains`, `getSubcommands`, `getTopLevelCommands`, `getPublicCommands`, `guiDomains`, `guiPages`, `guiEnvs`, `guiPython`, `flatGuiEnvs` |
| `format`    | alias of `formatter`          | — |

Both peer APIs also carry the generic injections `metadata` and `fromConfig`.

Status: no consumer in the repo reads this facet yet (verified by grep over
the tree, 2026-12) — it is declared for peers and stays internal-only.

## Known non-API (name collisions)

- `executeCommand` — a local `let` binding in
  `nixos/modules/infrastructure/stack-manager/ui/tui/actions.nix` that
  generates bash for the homelab TUI script. Not an ncc-cc API.
- `getCommandInfo` — never existed in any source or in Git history.

## See Also

- [Architecture](./architecture.md) - System architecture
- [Usage Guide](./usage.md) - Usage examples
- [CLI contract](./cli.md) - Command surface of this module
- [README.md](../README.md) - Module overview