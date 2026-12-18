# How the TUI Engine Works

> **Rewritten 2026-12-17 (Welle 17).** This file previously held a
> pre-shipment debug note (2025-12) describing a template API
> (`templates."5panel"`, `create5PanelTUI`, `buildTUIApp`) that was never
> implemented, and `module-manager` files (`tui.nix`, `actions.nix`) that
> have since been deleted (`29d5acdd`, `e2e1b1d7`). It stated in the present tense that the Bubble Tea
> binary did not exist — the engine has shipped since. The version below
> describes only the current architecture; every statement carries a
> file:line citation. Full history: `CHANGELOG.md` and `doc/implementation.md`
> (historical plan).
>
> Citation style: engine-internal files by bare name (relative to this
> module), consumers by repo-root-relative path.

## What the engine is

The TUI engine is a **builder/API provider** — not a component library, not a
runtime service:

- It assembles **one Bubble Tea binary per consuming module** from the
  engine's own `main.go` plus that module's own `ui/tui/*.go` sources
  (`createTuiBinary`, `config.nix:115`).
- It exposes a small API surface: `isEnabled` / `disabledHint` (`api.nix:5`,
  `api.nix:7-16`) and `createTuiScript` / `createTuiBinary` / `tuiEngineSrc` /
  `domainTui`, assembled into `apiValue` and onto the module config
  (`config.nix:235-242`).
- Every consuming module keeps its own TUI Go files. There is **no shared TUI
  base and no fallback**: a module without `ui/tui/*.go` fails the build with
  an explicit error (`config.nix:141-152`, "NO FALLBACKS").

## Build pipeline (`createTuiBinary`)

`config.nix:115` builds one isolated binary per module:

1. **Engine source** — `tuiEngineSrc` (`config.nix:89`) copies the engine's
   own files and installs a generated `go.mod` (`goModContent`,
   `config.nix:12`; written at `config.nix:85`) pinning the dependency set
   (bubbletea, bubbles, lipgloss, glamour, cobra, …).
2. **Merge** — the module's own `ui/tui/*.go` files are copied into
   `src/tui/` of the build tree, after any engine-side `src/tui` is removed
   (`config.nix:136`, `config.nix:142-145`). The engine itself ships no
   `src/tui/` package.
3. **No fallback** — if the module has no `ui/tui/*.go`, the build exits with
   an explicit error (`config.nix:147-152`).
4. **Compile** — `buildGoApplication` (`config.nix:161`) with
   `pname = "${moduleName}-tui"` (`config.nix:162`) and
   `modules = ./gomod2nix.toml` (`config.nix:166`).

**Binary name**: the produced executable is `bin/tui-engine` — the name comes
from the generated go.mod module path `core/management/tui-engine`, **not**
from `pname` (`config.nix:181-183`, `binaryName = "tui-engine"`). Consumers
must exec `${moduleBinary}/bin/tui-engine` (verified in
`nixos/core/management/module-manager/ui/tui/module-manager-tui.nix:55-58`).

**Go import contract**: the engine's `main.go` (package `main`) imports
`core/management/tui-engine/src/tui` (`main.go:9`) — that package is supplied
**by the consuming module** at build time, as `package tui` files (e.g.
`nixos/core/management/module-manager/ui/tui/model.go:1`).

## Runtime contract (`createTuiScript` + `main.go`)

`createTuiScript` (`config.nix:172`) builds the module binary (via
`createTuiBinary`, `config.nix:176`) and wraps it in a
`writeScriptBin "ncc-${name}-tui"` (`config.nix:185`). The wrapper:

- accepts `--debug`/`-d` and exports `NCC_TUI_DEBUG=1` (`config.nix:206`);
  other arguments are ignored;
- exports the panel configuration as environment variables:
  `NCC_TUI_TITLE` (`config.nix:209`), `NCC_TUI_FOOTER` (`config.nix:211`),
  `NCC_TUI_ACTION_CMD` (`config.nix:214`), `NCC_TUI_LIST_CMD`
  (`config.nix:216`), `NCC_TUI_DETAILS_CMD` (`config.nix:217`),
  `NCC_TUI_LAYOUT` (`config.nix:219`), `NCC_TUI_STATIC_MENU`
  (`config.nix:222`);
- `exec`s the module binary with the five panel commands as positional argv
  (`config.nix:225-230`): list, filter, details, actions, stats.

On the Go side, `main.go` parses those argv entries (`main.go:25-31`), fails
with a usage message when fewer than five are given (`main.go:22`), loads the
initial items via the list command (`main.go:41`), and starts the Bubble Tea
program with `tea.NewProgram(&model, tea.WithAltScreen())` (`main.go:54`).
Panel data is produced by the module's own commands (list panel: JSON array;
the engine's `domainTui` helpers emit `{ name, description, status, category,
path }` items, `lib/domain-tui.nix:8-14`).

The engine itself installs nothing — each consuming module adds the resulting
`ncc-<name>-tui` script to `environment.systemPackages`.

## Domain helpers (`lib/domain-tui.nix`)

Instantiated in `config.nix:239-241` with `createTuiScript` and
`getModuleApi` (cli-registry is reached via discovery, `lib/domain-tui.nix:5`
— law 1):

- **`buildDomainTui`** (`lib/domain-tui.nix:32`): generates the five panel
  scripts from cli-registry command attrsets (`toItem`,
  `lib/domain-tui.nix:8-14`) and calls `createTuiScript` with
  `actionCmd = "ncc <domain> {name}"`, `staticMenu = false`.
- **`buildRootTui`** (`lib/domain-tui.nix:69`): same wiring, but the list
  panel is built from `(getModuleApi "cli-registry").getDomains config` —
  one item per domain (`lib/domain-tui.nix:77-86`).
- Both helpers require the module's own `ui/tui/{model,view,update}.go`
  (`lib/domain-tui.nix:34-36`, `lib/domain-tui.nix:71-73`); without them they
  return a stub script that prints "This module has no TUI implementation."
  and exits `1` (`lib/domain-tui.nix:63-67`, `lib/domain-tui.nix:106-110`).

## Gating: `isEnabled` / `disabledHint`

- **`isEnabled getModuleConfig`** (`api.nix:7-16`): uses
  `tui-engine.enable` when it is not `null`; otherwise `!(desktop.enable)`
  when `desktop.enable` is set; else `false`.
- **`enable` option**: `nullOr bool`, default `null` = auto
  (`options.nix:17`; `template-config.nix:4`). `desktop.enable` defaults to
  `true` (`nixos/core/base/desktop/options.nix:16-19`), so the auto rule
  means: **TUIs off on desktop systems, on when desktop is explicitly
  disabled (headless)**.
- **`disabledHint`** (`api.nix:5` → `lib/disabled-hint.nix`): a bash snippet
  that prints an explanatory message to stderr and exits `1` — interpolated
  as the "off" branch of generated commands.

Canonical consumer (`nixos/modules/system/lock-manager/commands.nix:9-10`,
used at line 38):

```nix
tuiOn  = (getModuleApi "tui-engine").isEnabled getModuleConfig;
tuiOff = (getModuleApi "tui-engine").disabledHint;
# ...
tui) ${if tuiOn then ''exec ${lockTui}/bin/ncc-lock-tui'' else tuiOff} ;;
```

## Real consumer patterns (current code)

| Module | Pattern | Citation |
|--------|---------|----------|
| system-manager | `isEnabled`/`disabledHint` gating of `system --tui` | `nixos/core/management/system-manager/commands.nix:37-38,41` |
| system-manager | `domainTui.buildDomainTui` from cli-registry commands | `nixos/core/management/system-manager/ui/tui/domain.nix:5,9` |
| cli-registry | `domainTui.buildRootTui` for the root `ncc` TUI | `nixos/core/management/cli-registry/ui/tui/default.nix:4,11` |
| ssh-manager | full `createTuiScript` (own panel scripts, `layout = "fzf"`, `staticMenu = true`) | `nixos/modules/security/ssh-manager/client/ui/tui/default.nix:4,139-151` |
| module-manager | `createTuiBinary` + own `writeScriptBin` wrapper (exec `bin/tui-engine`) | `nixos/core/management/module-manager/ui/tui/module-manager-tui.nix:7,13-15,58` |

module-manager also shows the discovery wiring end to end: the TUI file is
imported by the module's `default.nix`
(`nixos/core/management/module-manager/default.nix:23`) and published through
the internal `moduleManagerTuiScript` option, read in `commands.nix:12`
(`nixos/core/management/module-manager/commands.nix:12`).

## See also

- [api.md](./api.md) — full API reference
- [usage.md](./usage.md) — usage guide with real consumers
- [architecture.md](./architecture.md) — high-level architecture
- [implementation.md](./implementation.md) — historical plan + implementation status
- [CHANGELOG.md](../CHANGELOG.md) — version history incl. the 2026 design pivot