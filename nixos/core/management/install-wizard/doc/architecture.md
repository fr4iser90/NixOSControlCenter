# Install Wizard — Architecture

How `ncc install` actually works: script-tree packaging, the data flow from
hardware detection to `nixos-rebuild switch`, and the UI surfaces. Written
from the code in this module (`scripts/default.nix`, `scripts/core/`,
`scripts/lib/`, `scripts/setup/`, `scripts/ui/`, `ui/gui/`, `commands.nix`).

## Surfaces

| Surface | Entry | Notes |
|---------|-------|-------|
| CLI | `ncc install` + `wizard` / `dry-run` / `apply` / `shell` | Registered in `commands.nix`; `apply` consumes a pre-made `NCC_INSTALL_SELECTION` without re-prompting. |
| GUI | `ncc install --gui` → domain page `install` (`ui/gui/page.py`) | DomainPage kit: preflight gate, wizard / dry-run / backup actions, remote deploy to a target host (`remote_deploy.py`, `remote_preflight.py`, `device_discover.py`). |
| GUI wizard | `ncc install wizard` → PySide6 window (`ui/gui/wizard.py`) | Stdout contract: one selection line on success (exit 0), cancel → 1, no display → 2. Answers go to an answers file (`NCC_GUI_ANSWERS_FILE`) as `KEY=values`. |
| Terminal | `NCC_INSTALL_UI=fzf` (fzf menus) | The terminal path of the installer. Deliberately **not** a Go tui-engine surface: `ncc install --tui` is rejected by the entry script ("install has no Go TUI"), and `scripts/ui/prompts/setup-mode.nix` fixes the naming contract (GUI = PySide6 wizard, fzf = terminal menus, TUI = Go tui-engine used by runtime domains). |

`ncc install shell` prints the `nix-shell` invocation for the resolved host
NixOS tree; the resulting shellHook (`scripts/default.nix`) exports the
`*_DIR` variables below and provides `install`, `install-gui`, `install-fzf`
aliases.

## Script-tree packaging (`scripts/default.nix`)

Every `scripts/**/*.nix` (except `default.nix` and declared data files) is a
function returning a `pkgs.writeText` bash body. The packager walks the tree
recursively:

- Bash wrappers → collected as `.sh` files in the `scriptTree` derivation,
  keeping the relative layout (`core/init.nix` → `core/init.sh`, …).
- Data files copied as-is: `setup/config/system-config.template.nix`,
  `setup/modes/install-bases/*.nix`, `setup/modes/host-blueprints/`.
- Skipped trees: `host-blueprints` / `install-bases` (copied separately) and
  the legacy `checks/` tree (hardware-check SSOT is the system-manager
  prebuild; see `scripts/lib/system-checks-bridge.nix`).
- Injection is limited to `pkgs`, `getModuleApi`, `getModuleMetadata`. A
  wrapper with a required argument outside that set fails evaluation with a
  pointer to the offending file — this catches data/helper `.nix` files that
  leaked into the bash walk.

Three bins are built: `ncc-install` (exports the env layout, then execs
`core/init.sh`), `ncc-install-dry` (sets `NCC_DRY_RUN=1` and forwards
`--dry-run`), `ncc-install-wizard` (runs `ui/gui/install_wizard.py` under
`python3` with PySide6). `packages/python.nix` and `packages/system.nix`
supply the nix-shell bootstrap inputs.

## Runtime environment layout

`ncc-install` exports `SCRIPT_ROOT` (the packaged script tree) plus
`CORE_DIR`, `LIB_DIR`, `UI_DIR`, `SETUP_DIR`, `CHECKS_DIR`, `SECURITY_DIR`,
`SYSTEM_DIR`, `PROMPTS_DIR`, `FORMATTING_DIR`, `RULES_DIR`, `MODES_DIR`,
`CONFIG_DIR`, and the config targets:

- `SYSTEM_CONFIG_DIR` (default `/etc/nixos`), `SYSTEM_CONFIG_FILE`
  (`system-config.nix`, legacy entry point), `MONOLITH_FILE`
  (`systemConfig.nix`), `CONFIGS_BASE` (`systemConfig/` leaf directory).
- `NCC_DEFAULT_LAYOUT=monolith` — new installs write the monolith layout
  unless a layout was chosen earlier.
- Source tree resolution: `NIXOS_CONFIG_DIR` / `INSTALL_ROOT` from
  `NCC_INSTALL_REPO` (option `repoPath` overrides it) or a cwd walk looking
  for a `flake.nix` + `core/management` marker.

`core/imports.nix` sources everything in order: lib (colors, utils, logging,
dry-run), the system-checks bridge and `lib/install/*` helpers (hardware
config, device targets, hosting, locale, users, bootloader), security
(password check, setup permissions), `lib/system/dependencies`, the prompt
libraries (`ui/prompts/*` incl. `ui/gui/gui-lib.sh`), `core/deploy-build`,
`setup/config` (secrets-setup, config-writer, apply-install-template), the
data collectors, and finally `load_mode_modules` for desktop/server/homelab/
custom (a hook for mode-specific `setup.sh` files; currently a no-op because
those mode directories do not exist in the tree — `setup/modes/` only carries
`install-bases/` and `host-blueprints/`).

## Main flow (`scripts/core/init.nix`)

```
init.sh
 ├─ parse --dry-run / --help
 ├─ check_hardware_config            (unless blueprint-only / skip-collect)
 ├─ collect_system_data              (unless blueprint-only / skip-collect)
 ├─ select_setup_mode                (GUI preferred, fzf fallback; or NCC_INSTALL_SELECTION)
 ├─ dispatch on the selection token:
 │    LOAD_BLUEPRINT:<path> / LOAD_PROFILE:<path> → apply_install_template
 │    IMPORT_CONFIG:<path>  → backup, copy to SYSTEM_CONFIG_FILE, deploy_config
 │    known profile names   → host-blueprints file → apply_install_template
 │    Desktop / Server / Homelab Server → install-bases preset
 │    anything else         → "From Scratch": synthesize a temp preset .nix
 │                            from "<systemType> [packages…]" → apply_install_template
 └─ result: dry-run → "sudo ncc install"; real run → "sudo ncc system-update"
    (+ phase-2 stacks hint when the answers file carries STACK_PROFILES /
      HOMELAB_TYPE)
```

### Hardware and checks

- `check_hardware_config` (`lib/install/hardware-config.nix`): picks the
  largest non-removable disk; exits early when `hardware-configuration.nix`
  exists or ESP (vfat) + root (ext4) partitions are already in place;
  otherwise repartitions (GPT, ESP 1 MiB–1025 MiB + ext4 root) after a typed
  `YES` confirmation, mounts under `/mnt`, runs
  `nixos-generate-config --root /mnt`, and copies the generated
  `hardware-configuration.nix` to `/etc/nixos`.
- CPU/GPU detection has **no duplicate implementation**:
  `lib/system-checks-bridge.nix` runs the system-manager prebuild binaries
  (`prebuild-check-cpu`, `prebuild-check-gpu`) when present and reads the
  resulting `cpu` / `gpu` fields from the hardware leaf config into
  `CPU_VENDOR` / `GPU_CONFIG`.

### Collectors (`scripts/setup/config/data-collection/`)

- `collect_system_data`: runs the check helpers (`check_locale`,
  `check_users`, `check_bootloader`, `check_hosting`), backs up the existing
  `system-config.nix` and the `systemConfig/` tree to
  `/var/backup/nixos/directories/systemConfig.<timestamp>` (keeps the 5 most
  recent), removes old-style config files (`clean_old_configs`), then writes
  the v1 modular configs from environment values and defaults via the
  config-writer functions. `restore_backup` restores the latest backups.
- `collect_server_data`: server-side counterpart — user/hosting data
  (email, domain, cached in `/tmp/script_last_values`), hosting merge into
  `core/base/localization`, overrides leaf, `buildLogLevel` merge into
  `core/management/system-manager`.

### Selection (`scripts/ui/prompts/setup-mode.nix`)

`select_setup_mode` honors `NCC_INSTALL_UI=gui|fzf|auto` (legacy `tui` /
`terminal` still force the fzf path). The GUI path runs
`ui/gui/select-setup-mode-gui.sh` and shares state through the answers file
(`ncc_gui_ensure_answers_file` / `ncc_gui_write_answer` / `ncc_gui_answer`);
rc 1 = cancelled, rc 2 = GUI unavailable → fzf fallback. The fzf path offers
install bases (system presets plus device targets matched to this machine),
"From Scratch" (system type → desktop environment → package multi-select with
conflict and dependency resolution via `setup-options` data), and advanced
options (load/list host blueprints, import an existing config).

### Apply (`scripts/setup/config/apply-install-template.nix`)

`apply_install_template <preset>` backs up the existing config, then parses
the preset file:

- Scalars and blocks (`systemType`, `hostName`, `timeZone`, `allowUnfree`,
  `bootloader`, `channel`, `desktop.environment`, hardware, users,
  `packageModules`, locale/keyboard, hosting email/domain) via grep/awk.
- `features`, `overrides`, `stackManager` via
  `nix-instantiate --eval --strict --json` (+ `jq`); missing tooling or
  missing modules soft-skip with a warning instead of failing the install.

Feature leaves are resolved by directory-name discovery under the target
tree's `core/` and `modules/` (`ncc_discover_module_relpath`, with soft
aliases `vm-manager` → `vm`, `homelab-manager` → `stack-manager`); each
enabled feature is written as a module config leaf. Hardware keeps live
detection unless the preset carries explicit values. Users default to the
primary install user (`SUDO_USER` → login → `whoami`) as `admin`.
`allowUnfree` is flipped automatically when the selected tokens require it
(gaming, steam, brave, nvidia, …). GUI answers are authoritative for package
selection when the answers file carries them. The run ends with
`deploy_config` unless `NCC_INSTALL_SKIP_DEPLOY=1`.

### Config facade (`scripts/setup/config/config-{paths,facade}.nix`)

Both are generated from the runtime SSOT
`system-manager/lib/config-facade.nix`, located through
`getModuleMetadata "system-manager"` (no hardcoded peer path). They provide
the layout-aware `write_module_config` / `ncc_read_module_config` /
`ncc_write_module_config` / `ncc_detect_layout` used by every writer:

- **monolith** (default): one `systemConfig.nix` with nested module paths.
- **split** (`NCC_LAYOUT=split`): one `systemConfig/<module-path>/config.nix`
  leaf per module.

`scripts/setup/config/config-writer.nix` builds on the facade with one
`write_*` function per module (system-manager, network, localization,
hardware, packages, desktop, audio, user, overrides, logging, hosting,
stack-manager, ssh, vm, bootentry, lock-manager, ai-workspace) plus
`clean_old_configs` for the pre-v1 file names.

### Deploy (`scripts/core/deploy-build.nix`)

`deploy_config` → `deploy_base_config`:

1. Stage `NIXOS_CONFIG_DIR/*` into `~/.local/nixos`
   (`NCC_DEPLOY_STAGING_DIR`).
2. Preserve machine-specific state from the target: `hardware-configuration.nix`,
   `flake.lock`, `.system-config.previous.json`, `secrets/`, and any
   installer-written `systemConfig.nix` / `systemConfig/` (writers land there
   before deploy and must survive the repo overlay).
3. Back up the target's `flake.nix`, copy staging → target, fix permissions
   (root:root, 644/755; `NCC_DEPLOY_SKIP_PERMS=1` skips).
4. `nixos-rebuild switch --flake <target>#<hostname>` (hostname from the
   monolith/`system-config.nix`, else `hostname`; `HOME=/root` when running
   as root; `NCC_DEPLOY_SKIP_REBUILD=1` skips). On failure the config stays
   in place and the manual rebuild command is printed.
5. Clean up staging; homelab targets get the completion message that hands
   over to the virtualization/admin user (`NCC_DEPLOY_NONINTERACTIVE=1` or
   no TTY skips the `su` prompt).

## Dry-run contract (`scripts/lib/dry-run.nix`)

`NCC_DRY_RUN=1` (`ncc install dry-run`, `install-dry`, or `--dry-run`): the
wizard, validation and selection still run; every mutation is logged via
`ncc_dry_skip` instead. Nothing is written under `/etc/nixos`, no password
files are created, no deploy copy happens, no `nixos-rebuild` runs. The
banner reads "Preview only — nothing will be written under /etc/nixos".

## Migration

`migrations/v1.0.0-to-v1.1.0.nix` removes the stale feature-catalog generator
and the legacy `scripts/checks` tree on hosts (see the module CHANGELOG).

## Related docs

- [cli.md](./cli.md) — CLI contract and Status.
- [usage.md](./usage.md) — quick usage.
- [setup-naming.md](./setup-naming.md) — install base / host blueprint /
  device target / package naming rules (do not mix the terms).
- [../scripts/README.md](../scripts/README.md) — older scripts overview
  (references a `checks/` tree that no longer exists; this document reflects
  the current tree).
- Repo-level install overview: `docs/install.md`.