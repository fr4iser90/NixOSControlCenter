# CLI — ai-workspace

> SSOT: [STANDARDS](../../../../core/management/cli-formatter/doc/standards.md) · [COPY](../../../../core/management/cli-formatter/doc/copy.md)

**Status:** `compliant`

## Commands

| Command | Purpose | Dry-run | Needs root |
|---------|---------|---------|------------|
| _(none)_ | Config / NixOS options only — no `ncc ai-workspace` CLI | N/A | N/A |

## Self-audit

- [x] No shipped CLI scripts with user-facing status
- [x] No local colors / `echo -e` / ANSI in module scripts
- [x] Dry-run documented or N/A
- [x] README links here

## Notes

Opt-in system workspace (Ollama / training containers, REST-API service,
database schemas). It is activated and operated entirely through NixOS
options (`systemConfig.modules.specialized.ai-workspace`) — including the
Docker root-mode integration in `core/base/packages` (`lib/docker-mode.nix`)
— so there is no user-facing `ncc` task to wrap. The module therefore ships
no `commands.nix` by design; this page is the documented deliberate absence.