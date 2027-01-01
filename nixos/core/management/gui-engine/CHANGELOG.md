# Changelog

All notable changes to the GUI Engine module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Documentation
- New `doc/architecture.md`: internal wiring and data flow written from verified
  code reading — Nix wrapper composition (`domain-gui.nix` / `root-gui.nix`),
  cli-registry registration channels (pages/envs/python payloads + catalog
  JSON), the Python runtime layout, and the generation-watcher soft/hard
  semantics; linked from the README and the doc index.

### Fixed
- `install_generation_watcher` honours `NCC_GUI_NO_GENERATION_WATCHER=1` as an
  opt-out. On-demand GUIs whose own packages are not advertised by the
  `ncc-gui` wrappers (e.g. the assistant, `ncc ai`) were permanently reported
  "stale" by `process_gui_stale()`, so the watcher hard-re-exec'd them in an
  endless loop (measured 2027-01-01). Such GUIs now skip the watcher instead of
  restarting forever.
- Standalone domain windows (`ncc <domain> --gui`, e.g. `ncc stacks --gui`) now remember size, position, and maximized state across launches via the `ncc_gui.window_geom` kit (per-domain `geometry/domain/<id>` key; debounced save on resize/move plus a save on close, so a GUI reload kill cannot lose the geometry). Previously they reopened at a hardcoded 960×640 on every start.
- Remote tree push (`push_nixos_tree_to_target`) now excludes `__pycache__/` and `*.pyc`, so gitignored Python bytecode from the Host working tree is no longer staged on the Target or synced into its `/etc/nixos` tree.