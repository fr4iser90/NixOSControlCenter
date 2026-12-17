# Changelog

All notable changes to the NixOS Control Center module will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Removed
- Dropped the leftover demo `commands.nix` — it only looked up the internal
  `api` facade without using it and installed the `ncc-hello` example stub into
  `environment.systemPackages`. The root module registers no commands of its
  own: the root `ncc` CLI is assembled by `cli-registry` from each domain
  module's `registerCommandsFor`, and this module's privileged helpers
  (`ncc-priv`, `ncc-priv-run`, `ncc-priv-security-tests`) are installed
  directly by `scripts/privileged-helper.nix` (see `doc/cli.md`).

## [1.0.0]

Earlier history predates changelog tracking: the module shipped as part of the
initial NCC control-center layout with `_version` 1.0.0, and no release notes
were kept before this file existed.