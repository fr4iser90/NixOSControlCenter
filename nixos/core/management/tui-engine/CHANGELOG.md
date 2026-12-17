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

### Changed
- `doc/implementation.md`: the stale plan checklist ("complete Bubble Tea
  implementation") is replaced by an Implementation Status section recording
  what the original plan delivered, what the per-module TUI isolation design
  superseded, and what remains open.
- `main.go` gofmt-formatted (import order) — whitespace-only, no behavior
  change. The new `tests/gates/validate-gofmt.sh` gate keeps every `.go`
  under `nixos/` clean from now on.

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