# Changelog

All notable changes to the cli-formatter module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

The module is at version `1.0.0`; its history before this file predates
changelog tracking and is intentionally not reconstructed here.

## [Unreleased]

### Added
- `CHANGELOG.md` in Keep-a-Changelog form; module stays at version `1.0.0`
  (docs-only change, no migration needed).

### Changed
- `interactive/tui/` (Bubble Tea draft): the three `TODO` stub markers in
  `main.nix` are resolved as intentional placeholders — explicit comments now
  document that the draft delegates to the real `ncc module-manager` /
  `system-manager` / `ssh-manager` commands instead of reimplementing them.
  Fixed a latent eval error in the same file: it used `pkgs` without binding
  it (signature is now `{ pkgs }:`); `default.nix` passes `pkgs` accordingly.
  The draft stays unwired (no module imports `interactive/tui/default.nix`);
  live TUIs go through tui-engine / per-module `ui/tui/`.
- `doc/cli.md` now states the deliberate no-CLI design explicitly (canonical
  `_(none)_` Commands-table row + Notes): cli-formatter is the output-standards
  engine consumed via `getModuleApi "cli-formatter"`, not a command domain.
  Also fixed the file-relative SSOT links (`./standards.md` etc.).
- `doc/api.md` + `doc/usage.md` brought to the post-fix state: the "Known
  broken" table now lists only the parked `tui.list/form/status` cluster (with
  the owner question), and the `usage.md` phantom `ui.menus.menu` / 2-arg
  `ui.boxes.box` examples are mapped to the real surface
  (`menus.mainMenuTemplate`, `boxes.infoBox`).

### Fixed

Latent eval bugs measured 2026-12-17 (one `nix-instantiate --eval --strict`
process per function before and after each fix; no consumer of any of these
functions exists repo-wide, so no call-site changes were needed):

- `core/text.nix`: `text.indented` — `"  " * level` is invalid Nix (string ×
  int); indentation now via `concatStrings (replicate level "  ")`.
- `components/lists.nix`: `lists.numberList`/`lists.checkList` — `lib.elemIndex`
  does not exist in nixpkgs lib (`hasAttr "elemIndex" lib` = false); added a
  local `elemIndex` helper.
- `components/tables.nix`: `tables.simple`/`tables.fancy` — unbound
  `makeString` and unbound `column`, plus a `foldl` accumulator that shadowed
  `max` and was applied as a function; now shared `columnWidthsOf`/`padCell`
  helpers based on `replicate`/`concatStrings`.
- `components/progress.nix`: `progress.progress`/`progressBar.simple`/
  `progressBar.detailed` — string × int bar arithmetic (`"#" * filled`); now a
  local `bar` helper via `lib.replicate`/`lib.concatStrings`.
- `components/boxes.nix`: `boxes.moduleDetailBox` — `undefined variable
  'infoBox'` (a non-recursive attrset cannot reference sibling attrs); the
  returned set is now `rec` (`infoBox` itself was always evaluable).
- `interactive/fzf.nix`: `fzf.multiSelect`/`fzf.singleSelect` —
  `${../status/badges.nix {…}}` called a path as a function; `badges`/
  `messages` are now bound through real imports in the `let` block.
- `interactive/menus.nix`: `menus.baseTemplate` — `text.clear` does not exist
  in `core/text.nix`; uses the bare bash `clear` command that
  `mainMenuTemplate` already uses (no new public API).
  `menus.fzfInterfaceTemplate` is fixed transitively via the fzf fix.
- `doc/usage.md`: the TUI-engine integration examples cited the deleted
  `core/base/desktop/` wrapper (`commands.nix:7`, `ui/tui/default.nix:8`);
  they now cite the live `core/base/network/` wrapper (`commands.nix:7`,
  `ui/tui/default.nix:9`). Doc-only, no code change.