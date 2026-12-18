# Changelog

All notable changes to the TUI Engine module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

The `_version` option and `_module.metadata.version` both sit at `1.0.0`,
introduced with the first implementation on 2025-12-27 and never bumped since
— no host-side cleanup was ever required, so the module has no `migrations/`.
The module began as a planning document and predates changelog tracking; the
milestones below are taken from the repository's git history, not from tagged
releases.

## [Unreleased]

### Added
- `CHANGELOG.md` for version tracking.

### Removed
- `package.nix`, `shell.nix`, `flake.nix` — the dead, non-evaluable
  package/dev trio from the first implementation (`17dfa974`, 2025-12-27;
  touched by `7d8d6fdf` 2026-02-03 and `4154abba` 2026-08-07). Evidence:
  zero references repo-wide (not discovery-convention files — discovery
  loads `default.nix`/`options.nix`/`api.nix`/`template-config.nix`; nothing
  imports the trio); `package.nix` fails the parser (bare `jq` at line 25,
  `go = null`, top-level `environment.systemPackages` in a non-module file)
  and describes the historical `module-manager-tui` package that today is
  built through the per-module `createTuiBinary` pipeline; `shell.nix` reads
  a module-local `flake.lock` that never existed in git history; `flake.nix`
  `callPackage`s the NixOS module as a package and is referenced by nothing
  (the module is not a flake input — hosts deploy `nixos/` via
  `ncc system-update`). The engine's build path is `config.nix`
  (`createTuiScript`/`createTuiBinary` + `gomod2nix.toml`).
- `builders.nix` — the orphaned `buildTUIApp` helper from the first
  implementation (`17dfa974`, 2025-12-27; last touched by `4154abba`
  2026-08-07, which only realigned its signature `go ? null` → `go`).
  Evidence: zero code references repo-wide and none in the full git
  history — `default.nix` imports only `options.nix`/`config.nix`, neither
  `config.nix` nor `api.nix` ever imported it (the `17dfa974` `api.nix`
  carried an empty inline `builders = {}` attr instead), the deleted
  `package.nix` defined `buildTUIApp` inline rather than importing this
  file, and `git log --all -S'./builders'` matches only the plan-doc tree
  line in `doc/implementation.md` (kept as the historical record). Its
  content duplicates build logic that runs differently today: `config.nix`
  `createTuiBinary` calls `buildGoApplication` directly (per-module source
  merge, `gomod2nix.toml`, no shell-completion `postInstall`), so the
  helper describes the historical `module-manager-tui` package shape, not
  the current pipeline. Never evaluated by any host (nothing imports it —
  it is not a discovery-convention file) → no host-side cleanup, no
  version bump (law 7 N/A, same as the deleted trio). The stale
  `doc/architecture.md` tree line for it is removed with this change.

### Changed
- `doc/api.md`, `doc/usage.md`, `doc/architecture.md`, `README.md`
  (docs-only): rewritten to describe only the implemented API surface —
  `isEnabled`, `disabledHint`, `createTuiScript`, `createTuiBinary`,
  `domainTui.buildDomainTui`/`buildRootTui`, `tuiEngineSrc`. Replaces the
  never-implemented `createMenu`/`createForm`/`createTable`/`createProgress`
  phantom API (audit EXT #7), corrects the `enable` documentation
  (`nullOr bool`, default `null` = auto), and swaps the phantom examples for
  real consumer patterns (lock-manager, cli-registry, ssh-manager,
  module-manager). No code or option changes; no version bump (no host-side
  impact — the removed files were never evaluated).
- `doc/implementation.md`: the stale plan checklist ("complete Bubble Tea
  implementation") is replaced by an Implementation Status section recording
  what the original plan delivered, what the per-module TUI isolation design
  superseded, and what remains open.
- `main.go` gofmt-formatted (import order) — whitespace-only, no behavior
  change. The new `tests/gates/validate-gofmt.sh` gate keeps every `.go`
  under `nixos/` clean from now on.
- `doc/explan.md` (docs-only): full rewrite — the pre-shipment debug note
  (2025-12) is replaced by "How the TUI Engine Works", describing the current
  architecture with file:line citations. The old file made false
  present-tense claims: the phantom template API (`templates."5panel"` /
  `create5PanelTUI` / `buildTUIApp`, never implemented), the
  `module-manager` files `ui/tui/tui.nix` and `ui/tui/actions.nix` (deleted
  in `29d5acdd` / `e2e1b1d7`), and "the Bubble Tea Go binary is not
  implemented yet" — the engine has shipped; every module TUI builds through
  `createTuiBinary` (`config.nix`). The rewrite documents the shipped design:
  per-module binaries merged from the engine's `main.go` plus the module's
  own `ui/tui/*.go` (no shared fallback, explicit build error), the panel
  runtime contract (`createTuiScript` argv + `NCC_TUI_*` env), `domainTui`
  helpers, `isEnabled`/`disabledHint` gating, and four real consumer patterns
  (lock-manager, cli-registry, ssh-manager, module-manager).
- `doc/implementation.md`: the "Superseded by the current design" status
  section now records the wave-14/15 deletions — the `package.nix` /
  `shell.nix` / `flake.nix` trio (`1e26a863`: non-evaluable `package.nix`
  with bare `jq`, `shell.nix` reading a `flake.lock` that never existed in
  git history, unreferenced `flake.nix`) and `builders.nix` (`b83c0a55`,
  orphaned from birth — created `17dfa974`, never imported). Plan body
  untouched (historical). Doc sweep re-run: no phantom references outside
  these two files and the existing historical contexts (CHANGELOG removal
  records, `doc/architecture.md` Decision 3 era mention).

- `doc/problem.md`, `doc/analysis.md`, `doc/templates.md`, `doc/templates2.md`,
  `doc/todo.md` (docs-only): die fünf Chat-artigen Debug-/Design-Notizen aus
  der Entwicklungszeit erhalten je einen Historisierungs-Header (Vorbild:
  `doc/implementation.md`) — was die Datei ist, Epoche mit verifizierten
  Commit-Referenzen (erstellt `17dfa974`/`b2d28b88` 2025-12-27, `d068b44d`
  2025-12-31, `53289660` 2026-02-01; letzte Berührung = reiner Umzug nach
  `doc/` in `5920933a` 2026-08-27), welche Präsens-Aussagen überholt sind
  (Overflow-Problem → Responsive-Layout-System `53289660`/`553d8584`,
  ausgeliefert `fddff333`; Pivot zu per-Modul-Binaries `fddff333`/`513151a1`/
  `6e6d3998`; `GetContentDimensions()` kommt repo-weit nur noch in
  `problem.md` vor; das Template-System lebt nur noch modul-lokal in
  `ui/tui/view.go`) sowie Zeiger auf die aktuellen Dokus (`explan.md`,
  `api.md`, `usage.md`, `architecture.md`, `implementation.md`). Notiz-Bodies
  und Dateilagen bleiben unverändert — Löschen/Verschieben bleibt
  Owner-Entscheidung. Docs-only ⇒ kein Versions-Bump (Law 7 N/A).
- `doc/usage.md` + `doc/explan.md` (docs-only): das `buildDomainTui`-Beispiel
  und die Consumer-Tabelle zeigen jetzt auf `system-manager/ui/tui/domain.nix`
  — den einzigen verbliebenen `buildDomainTui`-Konsumen. Das bisher zitierte
  lock-manager-Wrapper wurde mit der Wrapper-Charge (d6cc3a11) gelöscht; sein
  `commands.nix` hat einen No-TUI-Vertrag (exit 2) statt TUI-Gating.
  Docs-only ⇒ kein Versions-Bump (Law 7 N/A).

### Fixed
- `lib/domain-tui.nix`: the `hasTuiFiles` check in both `buildDomainTui`
  and `buildRootTui` used `builtins.pathExists "${modulePath}/ui/tui/….go"`
  — Nix interpolates a path into its `/nix/store` form, so `pathExists`
  tried to realize an unrealized store path and failed hard
  (`error: path '<hash>-<name>' is not valid`) for every caller. Now
  path+string concatenation (`modulePath + "/ui/tui/model.go"`), which
  resolves against the source tree. Latent until now: every existing TUI
  module (ssh-manager ×2, module-manager, system-manager) calls
  `createTuiScript` directly, so this branch never ran; the cli-registry
  root TUI (first `buildRootTui` consumer with Go sources) exposed it.
  Verified: existing file → `true`, missing file → `false`, module without
  `ui/tui/*.go` → `false` (stub path intact). No option/version change
  (law 7 N/A — bug fix, no host-side cleanup).

## Historical milestones (git history, not tagged releases)

- **2025-12-27** — Module starts as a plan document (`7a705d0b`); the first
  implementation lands the same day: Nix module surface, gomod2nix build,
  `main.go`, and `src/tui/` model/update/view/keymaps (`17dfa974`,
  `b2d28b88`). Version `1.0.0` is introduced in `17dfa974`.
- **2025-12-31 – 2026-02-03** — Layout management refined: responsive layout
  with viewport management and multiple templates, precise dimension
  handling (`d068b44d`, `53289660`, `553d8584`).
- **2026-02-27 – 2026-02-28** — Options and keymaps extended (`d3d3cf56`);
  FZF-style layout with preview (`749be9e2`); responsive layout templates
  (`fddff333`).
- **2026-02-28 – 2026-03-01** — Design pivot to the current shape: the
  engine's own `src/tui/` is removed (`fddff333`); the engine becomes a pure
  builder/API provider (`createTuiBinary`, `createTuiScript`, `domainTui`)
  and every domain module keeps its own `ui/tui/` Go sources, merged into a
  per-module binary at build time (`513151a1`, `6e6d3998`).
- **2026-08** — Assistant domain pack added (`ai/manifest.nix`,
  `ai/domains/tui.json`, `49e2b85f`); module docs consolidated under `doc/`
  (`5920933a`).