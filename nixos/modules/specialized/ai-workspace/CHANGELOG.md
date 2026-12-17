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