# Changelog

All notable changes to the NCC Assistant module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

The module `_version` option defaults to `1.0.0`, but earlier development
predates changelog tracking; no release history is reconstructed here.

## [Unreleased]

### Added
- `CHANGELOG.md` for version tracking.
- `doc/architecture.md` — internal architecture: Nix wiring, the shared
  `ToolRuntime`, MCP server/client, policy gates, on-disk stores, scheduling,
  harness adapters, surfaces, and the main data-flow paths.

### Changed
- GitHub Agent act-safe stubs (`core/workflows/github_agent_stubs.py`): the
  generated impressum/privacy stubs now use the explicit fill-in token
  `[EINZUTRAGEN]` instead of `TODO` placeholders, and the module docstring
  documents why — the stubs stay deliberately incomplete for the operator,
  while the product tree stays free of marker tokens. Previously generated
  stub files are left untouched (stubs are only written when missing).