# Changelog

All notable changes to the AI Workspace module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

The module `_version` option defaults to `1.0.0`, but earlier development
predates changelog tracking; no release history is reconstructed here.

## [Unreleased]

### Added
- `CHANGELOG.md` for version tracking.
- `doc/cli.md` documenting the deliberate no-CLI design: ai-workspace is
  activated and operated via NixOS options (containers, REST-API service,
  schemas) and ships no `ncc` commands, so it has no `commands.nix`.

### Removed
- 12 empty (0-byte) scaffold files that nothing references (verified against the
  module entry `default.nix`, `containers/`, `schemas/`, `llm/`, and the
  explicit REST-API file list in `llm/api/rest/default.nix`): top-level
  `services/huggingface.nix` + `services/ollama.nix` (Ollama is actually
  delivered via `containers/ollama/`, HuggingFace via the training containers in
  `containers/training/`), `llm/api/rest/middleware/{auth,logging}.nix`,
  `llm/api/rest/services/{huggingface,ollama}.nix`,
  `llm/training/{config,pipeline}/*.py` (5 files — the working training pipeline
  is `containers/training/`), and `schemas/postgres/default.nix`
  (`schemas/postgres/init.sql` stays; it is mounted into the postgres container).
  Empty `.nix` files do not parse at all, so any import of one would be a latent
  eval error. Details in `doc/architecture.md` ("Cleanup note").