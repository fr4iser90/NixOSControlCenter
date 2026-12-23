# NCC Assistant — architecture

Internal wiring and data flow. Product surfaces (what users see and sort)
live in [surfaces.md](surfaces.md); code placement and the packaging contract
are SSOT in [layout.md](layout.md). Where this file and those two disagree,
they win.

## Two halves, one runtime

The module is a NixOS module outside and a Python application inside. The Nix
side wires options, registration, packaging, and timers. The Python side is a
single shared `ToolRuntime` that every surface (CLI, MCP server, GUI page,
companion, tray) calls into — no surface carries its own business logic.

## Nix wiring

| File | Role |
|------|------|
| `default.nix` | Module metadata (`specialized`/`ai`, beta, v1.0.0) + imports of `options.nix`, `commands.nix`, `schedules.nix`, `focus-block.nix` |
| `options.nix` | All options under `systemConfig.modules.specialized.ncc-assistant`; internal `_version` (`1.0.0`) and `_dependencies` (`cli-registry`, `system-manager`) |
| `commands.nix` | Registers GUI domain/page `ai` via cli-registry (the domain's `enabled` follows `cfg.enable`); under `mkIf enable`, registers the `ncc ai` manager command wrapping the packaged binary (30+ subcommands) |
| `package.nix` | Builds the Python app (`appRoot` is the only PYTHONPATH entry) and the wrappers `ncc-assistant`, `ncc-assistant-mcp`, `ncc-assistant-tray`, `ncc-assistant-companion`, `ncc-focus-netblock`, plus the `ncc-assistant-config` helper; exports the env contract below |
| `schedules.nix` | Turns `agent.schedules` into systemd timers (agent goal / workflow / probe). Each timer starts with a kill-switch check (`$XDG_CONFIG_HOME/ncc-assistant/DISABLE`) and a presence-paused check |
| `focus-block.nix` | Optional: hosts-block generation for focus domains + ships `ncc-focus-netblock` (timed nft blocks) |
| `api.nix` | `getModuleApi "ncc-assistant"` → `package` factory for modules that build this app |
| `lib/` | Build-time discovery via module-manager: `discover-domain-ai.nix` aggregates every module's `ai/` pack (tools, docs, skills, domains, context); `discover-modules-index.nix` builds the module inventory for the knowledge append. Runtime `list_modules` instead uses live `ncc modules list --json` |
| `ai/` | This module's own domain pack — the same shape every module publishes for the assistant |

### Env contract (wrappers → Python)

`Settings` (`core/store/config.py`) reads everything from environment injected
by the wrappers; the Python code holds no host paths:

- `NCC_ASSISTANT_CONFIG_BIN` → the `ncc-assistant-config` helper. Config
  read/write go through the system-manager facade (`ncc_read_module_config` /
  `ncc_write_module_config`) against `NIXOS_DIR` (default `/etc/nixos`);
  fragment validation uses `nix-instantiate`.
- `NCC_DATA_ROOT` / `NCC_PROMPTS_ROOT` → shipped catalogs (`data/agents`,
  `data/mcp`, `data/eval`, `data/prompts`).
- `NCC_KNOWLEDGE_ROOT` → build-time knowledge generated from every module's
  `ai/` packs.
- `NCC_ASSISTANT_API` / `_ENDPOINT` / `_MODEL` / `_MAX_TOKENS` /
  `_TEMPERATURE` → LLM connection (endpoint default `http://localhost:11434/v1`).
- `NCC_ASSISTANT_ALLOW_WRITE`, `NCC_ASSISTANT_MCP_ALLOW_WRITE`, and the
  confirm-rank exports → policy gates (next section).

## Python runtime (`core/`)

Grouping is layout-gated; [layout.md](layout.md) decides where new files go.

### `core/runtime/` — the shared engine

- `runtime.py` — `ToolRuntime`: the one implementation of every builtin tool
  (`TOOL_DEFINITIONS` is the canonical list: module read/apply/validate/
  propose, knowledge search/explain, system apply/preflight/health/backups,
  memory add/list/forget, shell tools). Every mutating call passes the
  kill-switch, presence, rate-limit, and confirmation gates first.
- `registry.py` — unified tool registry merging builtins + domain packs
  (other modules' `ai/tools/*.json`) + user shell tools + MCP servers;
  role/permission filtering; LLM-safe name mapping.
- `agent.py` — goal-driven agent runner: grants and ceilings, profiles, job
  store, notifications, presence.
- `session.py`, `llm.py`, `history.py`, `memory.py`, `context.py`,
  `capacity.py` — chat sessions, streaming LLM client, session history,
  persistent notes, context assembly.
- `mcp_server.py` — exposes `ToolRuntime` as a stdio MCP server
  (`ncc-assistant-mcp`, FastMCP name `ncc-assistant`): the module-config tool
  family, knowledge, system ops, and memory tools. This is how external
  coding agents drive NCC.
- `mcp_client.py` — outbound MCP client pool for external servers (catalog
  `data/mcp/*.json`: git, github, fetch, filesystem).

### `core/policy/` — gates every mutating action passes

Permission ladder (`permissions.py`), tool allow/deny profiles
(`profiles.py`), audit log (`audit.py`), budgets, red-team pack,
notifications. The confirm mode is a rank (`never` < `writes` < `always`) that
a systemd unit may only raise, never lower (clamp logic in `package.nix`).

### `core/store/` — state on disk

`paths.py` centralizes everything: `config_home()` =
`$XDG_CONFIG_HOME/ncc-assistant` (sessions, jobs, secrets, workspaces,
providers, preferences, presence, shortcuts, schedules, the `DISABLE`
kill-switch) and `data_root()` = `NCC_DATA_ROOT`, falling back to
`<module>/data` in a dev checkout.

### `core/scheduling/`, `core/catalogs/`, `core/workflows/`, `core/render/`

- `scheduling/` — frequency parsing, per-scope grants, watchdogs, probes,
  chain/poll guards.
- `catalogs/` — workflow blueprints (`data/agents/*.json`), eval cases,
  marketplace, health/maintenance checks, diff-review helper.
- `workflows/` — execution engine (per-task branch → validate → PR, git
  pathset rules), the GitHub Agent (board, campaign, act-safe stubs in
  `github_agent_stubs.py`), site check, workspace lifecycle.
- `render/` — Qt-free transcript/trace rendering shared by the surfaces.

## Harness adapters (`harness/`)

`resolve.py` picks a backend per run: `native` (the builtin runner above),
`qwen` (Qwen Code CLI), `dsh`. Env overrides: `NCC_ASSISTANT_HARNESS` /
`NCC_ASSISTANT_CODING_HARNESS`; coding-tagged work probes installed backends
(`auto`). `mcp_inject.py` passes the MCP config through to external harnesses.

## Surfaces

All surfaces are thin over `core/`:

| Surface | Entry | What it is |
|---------|-------|------------|
| CLI | `cli/` (`python -m cli`) | `ncc ai …` — chat REPL, agent runs, jobs, MCP, secrets, workspaces, workflows, github-agent, … |
| Window | `window/` + `widgets/` | Multi-tab assistant window (`ncc ai gui`) |
| Companion | `companion/` | Avatar overlay with the left-rail shell (see surfaces.md) |
| Tray | `tray/` | Tray daemon |
| GUI page | `ui/gui/page.py` | Control-Center shell page (registered via cli-registry) |
| Voice | `voice/` (via `python -m cli voice …`) | Wake word/PTT → STT → agent → TTS; `ncc ai voice …`, service `ncc-voice` |

`plugins/` (doomscroll, morning_brief) are desktop host features hosted by
companion/GUI ticks — not agent jobs (see surfaces.md).

## Data flow

1. **External agent → MCP tool call**: agent → stdio → `mcp_server.py` tool →
   `ToolRuntime` method → policy gates → `ncc-assistant-config` helper
   (facade read/write) or `nix-instantiate` / `ncc` subprocess → JSON result.
2. **Workflow / agent run**: catalog JSON (`data/agents`) → goal + skill
   render → `agent.py` runner → LLM (`llm.py`) → tool calls via `registry.py`
   (builtin / domain / shell / MCP) → policy + confirmation → audit append →
   job store; transcripts via `core/render/`.
3. **Scheduled run**: systemd timer (`schedules.nix`) → wrapper checks
   `DISABLE` + presence → `ncc ai agent run` / workflow → same pipeline as 2.
4. **Voice turn**: wake word/PTT → VAD recording → gateway STT →
   `voice/agent_bridge.py` → harness per `voice.agent.harness` (`qwen`/`dsh`
   via `get_harness().send()`) or native `run_agent` → last assistant event →
   gateway TTS → `pw-play`. The agent's grant/confirm ceilings apply
   unchanged — the transcript is the prompt, nothing else translates it.

## Tests and gates

- `tests/gates/validate-assistant-layout.sh` — tree layout + packaging
  contract (negative proof: `tests/ncc-assistant/test_layout_gate_v1.py`).
- `tests/gates/validate-ncc-assistant-python.sh` — Python sanity for the
  module tree.
- `tests/ncc-assistant/` — witness tests (e.g. catalog loaders must load from
  this tree's `data/`, not an empty fallback).