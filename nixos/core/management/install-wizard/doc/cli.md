# CLI — install-wizard

> SSOT: [STANDARDS](../../cli-formatter/doc/standards.md) · [COPY](../../cli-formatter/doc/copy.md)

**Status:** `compliant`

## Commands

| Command | Purpose | Dry-run | Needs root |
|---------|---------|---------|------------|
| `ncc install …` | Guided install | yes (`--dry-run` / `ncc-install-dry`) | varies |

## Self-audit

- [x] `colors.sh` generated from `getModuleApi "cli-formatter"`
- [x] `logging.sh` bridges formatter palette + badge tags; honors `NCC_CLI_NESTED=1`
- [x] Dry-run banner: `Preview only — nothing will be written under /etc/nixos`
- [x] Main `init` flow: header → dry banner → work → result → `Next:`
- [x] README links here

## Notes

**No-TUI contract (owner decision 2026-12-18):** `ncc install --tui` is
rejected with exit 2 ("install has no Go TUI; use --gui or fzf via
nix-shell", `commands.nix`). The terminal path is the fzf wizard
(`scripts/ui/prompts/setup-mode.nix`: GUI preferred with fzf fallback,
`NCC_INSTALL_UI=gui|fzf|auto`) — the Go tui-engine is deliberately not
used by the installer. Exempt from the TUI-parity audit item — see
`docs/roadmap/deferred.md`.

Script tree packaging passes `getModuleApi` into all script nix files.
Nested callers set `NCC_CLI_NESTED=1` so children skip header / dry banner / Next.

**Step copy still evolving** — intermediate wizard prompts/sections use the logging bridge but have not had a full copy.md wording pass. Skeleton for the main install command is met.
