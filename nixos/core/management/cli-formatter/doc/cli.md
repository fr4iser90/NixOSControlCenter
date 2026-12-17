# CLI — cli-formatter

> SSOT: [STANDARDS](./standards.md) · [COPY](./copy.md) · [API](./api.md)

**Status:** `compliant` (this module *is* the formatter)

## Commands

| Command | Purpose | Dry-run | Needs root |
|---------|---------|---------|------------|
| _(none)_ | Engine module — no `ncc cli-formatter` CLI; the surface is the `getModuleApi "cli-formatter"` API other modules call | N/A | N/A |

## Role

Core always-on module. Other modules must use:

```nix
ui = getModuleApi "cli-formatter";
```

## Offers

See [STANDARDS §2](./standards.md) — messages, badges, text, tables, lists, boxes, progress, prompts, spinners, fzf, menus, tui, colors.

## Planned helpers

`ui.flow.{dryRunBanner,step,confirmYesNo,verboseGate,copyableError,nextHint}` — listed in STANDARDS §2 gaps.

## Self-audit

- [x] Single palette in `colors.nix`
- [x] API exported via `api.nix` / `getModuleApi`
- [x] Docs (`api.md` / `architecture.md` / `usage.md`) use `getModuleApi "cli-formatter"` only
- [x] COPY + STANDARDS for other modules

## Notes

cli-formatter is the CLI output-standards engine, not a command domain: it
deliberately ships no `commands.nix` and registers no `ncc` commands. Its
CLI surface is the library API consumed via `getModuleApi "cli-formatter"`
(see [usage.md](./usage.md) and [api.md](./api.md)); the absence of a
registered command is the documented design, not a gap.