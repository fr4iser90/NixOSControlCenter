# CLI — nixos-control-center

> SSOT: [STANDARDS](../cli-formatter/doc/standards.md) · [COPY](../cli-formatter/doc/copy.md)

**Status:** `compliant`

## Commands

| Command | Purpose | Dry-run | Needs root |
|---------|---------|---------|------------|
| _(none)_ | No `ncc` subcommands registered by this module — the root `ncc` CLI is assembled by `cli-registry` (see Notes) | N/A | N/A |
| `ncc-priv` / `ncc-priv-run` | Privileged user-pkg + account writes | no | yes (pkexec/sudo) |
| `ncc-priv-security-tests` | Policy self-tests | N/A | no |

## Self-audit

- [x] `getModuleApi "cli-formatter"` in `config.nix` API + `privileged-helper.nix`
- [x] Privileged OK/error/permission status via `ui.messages`
- [x] User-visible errors and success paths include `Next:` (honors `NCC_CLI_NESTED=1`)
- [x] Dry-run documented or N/A (mutating; no dry-run by design)
- [x] Verbose detail gated with `-v` where applicable (short / machine surfaces OK)
- [x] README links here

## Notes

This is the NCC **root package module**: it deliberately registers **no**
commands via `cliRegistry.registerCommandsFor`. The root `ncc` CLI does exist —
it is assembled by the `cli-registry` module, and every domain module registers
its commands in its own `commands.nix`. What this module ships directly:

- Standalone privileged helpers `ncc-priv` / `ncc-priv-run` /
  `ncc-priv-security-tests`, installed as plain `environment.systemPackages`
  entries by `scripts/privileged-helper.nix` and
  `scripts/privileged-security-tests.nix` — invoked directly or via pkexec, not
  as `ncc` subcommands.
- The internal `api` facade option (`formatter` / `registry` via
  `getModuleApi`) that `config.nix` exposes to peers.

Facade API exposes `formatter` to peers. Security-test PASS/FAIL lines stay plain for grep (machine-readable). Docs under `*.md` may still use emoji checklists (not CLI status).
