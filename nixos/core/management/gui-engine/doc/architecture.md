# GUI Engine — Architecture

Internal wiring and data flow of the shared Qt/PySide6 engine, written from
the code in this module (`default.nix`, `api.nix`, `config.nix`, `domain-gui.nix`,
`root-gui.nix`, `package.nix`, `lib/`, `python/ncc_gui/`) and the cli-registry
channels it consumes. Binding design contract: [gui-design.md](./gui-design.md);
UI-thread / cache rules: [performance.md](./performance.md); page-load states:
[page-load.md](./page-load.md). Where this file and those disagree, they win.

## Two halves, one runtime

The module is a NixOS module outside and a Python package inside. The Nix side
composes two launcher wrappers (`ncc-gui`, `ncc-domain-gui`) from cli-registry
registrations and ships the generation-notify activation script. The Python side
is one shared `ncc_gui` package: it loads a catalog, resolves domain pages,
renders Chrome + Document, and re-execs itself when the system generation
changes. Domain **content** never lives here — each module's `ui/gui/page.py`
arrives as a staged Python payload.

## Nix wiring

| File | Role |
|------|------|
| `default.nix` | Module metadata (`core`/`management`, subcategory `gui-engine`, stable, v1.0.0) + imports of `options.nix`, `config.nix`. No `commands.nix` — this is an engine module; it is launched through cli-registry's `ncc` wrapper and domain entry scripts |
| `options.nix` | `enable` (`nullOr bool`, default `null` = auto), internal `_version` (`1.0.0`), internal `api` |
| `config.nix` | Under `mkIf guiOn`: hicolor icon theme + `ncc.desktop` entry (`exec ncc`); activation script `ncc-gui-generation` (see below) |
| `api.nix` | `getModuleApi "gui-engine"` — see next section |
| `package.nix` | Engine source derivation (`python/ncc_gui` + assets) and a `pythonEnv` (PySide6, pyte). Exposed via `api.package`; peers (ncc-assistant, chronicle) build their own apps on it |
| `domain-gui.nix` | Builds the shared `ncc-domain-gui` wrapper — see below |
| `root-gui.nix` | Builds `ncc-gui` on top of `domain-gui.nix` (`shared`); execs `python -c 'from ncc_gui.root import main; …'` |
| `lib/mk-domain-pages.nix` | Aggregates registered `guiPages` into one importable package tree (below) |
| `lib/export-gui-envs.nix` | Flat `{ VAR = "…"; }` → bash `export` lines for the wrappers |
| `lib/disabled-hint.nix` | The "GUI is not installed" hint domain entries exec when `gui-engine` is off |
| `template-config.nix` | Default template: `enable = null` (auto) |

### Enablement (`api.isEnabled`)

Mirrors tui-engine: `enable = null` (default) → enabled when `desktop.enable`
is true, disabled on headless; `desktop.enable` unknown → off. Explicit
`true`/`false` in systemConfig wins. Domain entries branch on
`isEnabled` / `disabledHint`; `config.nix` ships icon/desktop-entry/activation
only when on.

### Wrappers (`domain-gui.nix` → `root-gui.nix`)

Both wrappers are composed from cli-registry output only — no peer module is
named:

- `guiPages = cliApi.guiPages config` → `lib/mk-domain-pages.nix` copies every
  registered `ui/gui/*.py` (beside `page.py`) into `ncc_domain_page/<id>/`
  (id dashes → underscores; a missing `page.py` fails the build; a generated
  `__init__.py` re-exports `page.py` when the module ships none).
- `guiEnvs = cliApi.flatGuiEnvs config` plus each `registerGuiPython` payload's
  `env` → `export` lines (`lib/export-gui-envs.nix`).
- `guiPython = cliApi.guiPython config` → per-payload `root` becomes a PYTHONPATH
  entry. Payload roots stay in the store and are **never copied**: the engine's
  own root comes first so a payload shipping an `ncc_gui` of its own cannot
  shadow the engine's.
- `registerGuiPython` `fingerprint` paths (generated indexes a payload reads by
  path, which cannot be tree-hashed here) are collected into
  `NCC_GUI_FINGERPRINT` — the reload watcher treats a change as hard (below).
- `NCC_EXPECTED_CONFIG_VERSION` = system-manager
  `components/config-migration/schema.nix` `currentVersion` (via
  `getModuleMetadata "system-manager"`); the Target probe classifies
  `needs_update` against it.
- `NCC_PACKAGES_BIN` / `NCC_PACKAGES_CATALOG` = the packages module's CLI and
  its build-time catalog JSON (`getModuleMetadata "packages"`).
- `QT_QPA_PLATFORM` defaults to `xcb`; the domain wrapper's `PATH` gets the
  packages CLI + `nix`.
- `root-gui.nix` reuses the same `shared` bundle; its `ncc-gui` instead defaults
  `NCC_PACKAGES_BIN` to the bare name `ncc-packages` (resolved via PATH).

### Generation activation script (`config.nix`)

After the new system is linked, activation writes the new profile path:

```text
readlink -f /run/current-system > /run/ncc/generation.tmp.$$
mv -f  /run/ncc/generation.tmp.$$ /run/ncc/generation   (atomic replace)
```

`/run/current-system` stays the **SSOT**; `/run/ncc/generation` exists only so
inotify/directory watches fire (atomic `mv`, never in-place write).

## Registration channels (cli-registry)

Domain modules plug in through `getModuleApi "cli-registry"`:

| Call | Config leaf | GUI-engine consumption |
|------|-------------|------------------------|
| `registerGuiDomain id {label, description, enabled, group, alwaysVisible}` | `guiDomains` | Sidebar stub via the catalog JSON (`group` = "core"/"features"; `alwaysVisible` defaults to `group == "core"`) |
| `registerGuiPage id ./ui/gui` | `guiPages` | `ncc_domain_page/<id>` package (page kit contract: `create_page()` and/or `Page`) |
| `registerGuiEnv id {NCC_…=store path}` | `guiEnvs` | Baked `export` lines in both wrappers (catalogs, domain bins) |
| `registerGuiPython id {root, env?, fingerprint?}` | `guiPython` | PYTHONPATH entry + env + declared fingerprint paths |

The **sidebar catalog JSON** is built by cli-registry, not here:
`scripts/main-script.nix` merges top-level command rows (actions = child verbs,
excluding `tui`/`gui`/`manager`) with `guiDomains` stubs through
`lib/merge-gui-catalog.nix` — stubs first, so a stub's `enabled` /
`alwaysVisible` wins over command rows (which always carry `enabled=true`).
The result is written as `ncc-gui-catalog.json` and exported by the `ncc`
wrapper as `NCC_GUI_CATALOG` (JSON **text**, not a path). `reload.py` re-reads
it from the wrapper on soft generation.

Domain windows: each module's entry script does
`domainGui = (getModuleApi "gui-engine").domainGui pkgs config` and execs
`${domainGui}/bin/ncc-domain-gui <id>` for `ncc <domain> --gui` (or the
`disabledHint` when off). `api.domainGuiBundle` gives peers (packages, hyprland,
system-manager GUI wrappers) the whole bundle instead of just the wrapper.

## Python runtime (`python/ncc_gui/`)

| Group | Modules | Role |
|-------|---------|------|
| Entry | `app.py`, `root.py`, `domain_gui.py` | `ensure_app()` creates the shared `QApplication` once and installs the generation watcher once per process; `root.main` builds `NccShell`; `domain_gui.main` builds a standalone `_DomainWindow` (geometry kit, per-domain `geometry/domain/<id>` key) |
| Catalog | `catalog.py`, `shell_state.py`, `nav_visibility.py` | `load_domains()` parses `NCC_GUI_CATALOG` only (empty/invalid → no sidebar, nothing hardcoded); `ShellChromeState` holds the catalog slice + current domain; `domain_nav_visible()` is the pure sidebar rule set (no Qt, no domain-id hardcodes) |
| Page resolution | `pages/resolve.py`, `pages/generic.py`, `pages/base.py` | `create_page_for(info)`: import `ncc_domain_page.<id>` → `create_page()` or `Page`; `ImportError` → `GenericDomainPage(info)` |
| Page kit | `scaffold.py`, `commit_bar.py`, `dialogs.py`, `theme.py`, `widgets.py`, `ansi.py` | `DomainPage` (fixed Header → Content → Activity → Footer order), CommitBar stage/Save/Undo/Apply, `APP_STYLE`, `FormValueLabel`, `confirm`/`error`, ANSI strip |
| Chrome | `shell.py`, `target_bar.py`, `target_bus.py`, `session_ux.py`, `chrome_prefs.py` | `NccShell` = Chrome (nav/target/gate) + one Document; `TargetBus` signals; chrome prefs (`~/.config/ncc/gui-chrome.json`) |
| Fleet session | `target_session.py`, `target_probe.py`, `target_state.py` | candidate → Connect → probe → gate; `NCC_TARGET_HOST` only while connected; `LOCAL_ONLY_DOMAINS = {"ssh"}`; persisted reconnect candidate `~/.config/ncc/active-target` |
| CLI bridge | `remote.py` | `build_ncc_argv` (local or `ssh host -- ncc …`), `build_elevated_ncc_argv` (root → `sudo -n` → `pkexec` → interactive sudo; remote: `ssh host -- sudo -n ncc …`), `target_from_env` |
| Collectors | `domain_fs_status.py`, `system_fs_status.py` | Read domain/System settings from `/etc/nixos` (local or SSH) as display fallback when `ncc … status` is missing/stale on remote hosts |
| Generation | `reload.py` | Watcher, fingerprint, soft/hard restart, Activity persistence (below) |
| Settings | `settings/` | `SettingsTabSpec` protocol; `discover_settings_tabs()` = core tabs (General, Safety) + `ncc_domain_page.<id>.settings.get_settings_tab()`, filtered by `requires_domains` against enabled catalog ids |
| Support | `branding.py`, `window_geom.py`, `pty_terminal.py`, `push_tree.py`, `ssh_labels.py`, `ssh_auth_dialog.py`, `update_source_dialog.py` | Icon (`NCC_GUI_ICON` override), geometry persistence, embedded PTY, config push helpers |

### Page runtime contract (`scaffold.py`)

- Actions declare intent: `add_action(..., ncc=(domain, verb, …))` or
  `local=True` (`DeclaredAction`) — tests/catalog checks read that contract.
- `run_ncc` (sync, short user-initiated), `run_ncc_async` (current user, CLI may
  self-elevate), `run_ncc_root` (elevated order above). All async runs use a
  `QProcess` **parented to the app, never the page**; unkillable children are
  reaped via `_orphaned_procs`.
- `abort_background_work()` on document unmount/close kills in-flight `ncc`
  (gated by `tests/gui/test_page_load_states.py`).
- Load lifecycle `schedule_load` / `begin_load` / `end_load` / `load_ncc_status`
  implements the paint-first contract in [page-load.md](./page-load.md).
- Activity persists to `~/.cache/ncc/gui-activity/<key>.txt` (capped,
  `ACTIVITY_MAX_CHARS`) so a hard re-exec or document rebuild does not lose it.
- `soft_switched` handling is split by host: standalone domain windows `reload()`
  the visible page; pages under `NccShell` skip it (document recreate owns soft).

### Shell: Chrome + Document (`shell.py`)

- Exactly one mounted domain page (plus parked sticky `ai`/`ssh` from
  `STICKY_DOMAIN_IDS`, kept in a hidden park while other domains are shown).
- Navigating destroys the previous document (Activity persisted, background
  work aborted) unless it is sticky.
- Gate banner + sidebar projection follow the Target session state
  (`idle`/`candidate`/`connecting`/`blocked`/`needs_install`/`needs_update`/
  `ready`); while remote-gated, the sidebar is limited to a per-gate allowlist
  plus `LOCAL_ONLY_DOMAINS`; when `ready`, badges come from the probe's
  `module_enables`.
- Soft generation: refresh catalog → drop stickies → rebuild nav → force
  remount the current document (or select first visible).

### Generation watcher (`reload.py`)

Event-driven, **no polling** (GUI-DESIGN §12):

1. **Triggers** — `QFileSystemWatcher` on `/run`, `/run/ncc`, the notify file,
   `/run/current-system`, and `sw/bin` (re-armed after every event because
   replace/rename drops watches), plus a focus fallback (`applicationStateChanged`
   → Active). Events debounce 500 ms.
2. **SSOT** — `current_generation()` resolves `/run/current-system` first; the
   notify file is only a trigger and may lag (gated by
   `GenerationSsotTests`).
3. **Fingerprint** — `profile_gui_fingerprint()` discovers GUI launchers under
   `sw/bin` by name only (`ncc-gui`, `ncc-domain-gui`, `ncc-*-gui`; a peer's CLI
   wrapper is not GUI state), strips bash `${…}` from wrapper PYTHONPATH values,
   and hashes every importable package dir (`__init__.py`) under each root —
   keyed `pkg@root.name=hash`. Because hashing is per package dir, sibling data
   dirs (catalogs) are never digested — a catalog change must not re-exec the
   GUI. Excluded entirely: soft-only path markers (`ncc-domain-gui-src`,
   `ncc-gui-catalog`, `ncc-domain-ai-tools`) and the generated `ncc_domain_page`
   package (module toggles must stay soft; the package name is matched on the
   dir name only, so a soft-only root name cannot blank the digest of packages
   below it). A root without any package dir is hashed whole (`tree@root.name`)
   unless it is soft-only. Declared `NCC_GUI_FINGERPRINT` paths join as
   `payload_file=` lines. If wrappers are unreadable mid-switch, this process's
   own PYTHONPATH roots are hashed.
4. **Stale** — `process_gui_stale()` compares the profile's advertised package
   dirs against `sys.modules` `__file__` locations: a loaded module from an old
   store path forces hard restart even on an unchanged fingerprint.
5. **Decision** (`_evaluate`): generation moved + same fingerprint + not stale →
   **soft**: `refresh_catalog_env()` (re-reads the catalog JSON referenced by the
   `ncc` wrapper), `refresh_runtime_paths()`, emit `soft_switched`. Fingerprint
   changed or process stale → **hard**: title "— reloading GUI…", 900 ms delay,
   persist Activity, `os.execve` (PYTHONPATH stripped from the new env). Empty
   fingerprint while not stale → wait for the next event (mid-switch).
6. **Relaunch argv** — default re-execs `sys.argv` with `ncc*` names resolved
   against the active profile; the root shell overrides it to resume the current
   domain (`NCC_GUI_RESUME_DOMAIN`), standalone windows to `ncc <domain> --gui`.

Debug: `NCC_GUI_RELOAD_DEBUG=1` logs evaluate/restart decisions to stderr.

## Data flow

1. **Build time**: module registers via cli-registry → catalog JSON + page/env/
   payload collections → `api.nix` feeds `domain-gui.nix`/`root-gui.nix` →
   store wrappers with baked env.
2. **Root launch**: `ncc` (with display) or `ncc gui` → cli-registry `launchGui`
   exports `NCC_GUI_CATALOG` + `NCC_HOST_POLICY` (+ assistant env when enabled)
   → `exec ncc-gui` → `root.main` → `load_domains()` → `NccShell` → nav mount →
   `create_page_for` → `DomainPage`.
3. **Domain window**: `ncc <domain> --gui` → module entry script →
   `exec ncc-domain-gui <id>` → `domain_gui.main` → same `create_page_for` →
   `_DomainWindow` (geometry restored/persisted).
4. **Page data**: mount widgets only → `schedule_load` → `begin_load` → async
   `ncc …` via `QProcess` (local or `ssh <target>`) → fill widgets → `end_load`;
   Activity accumulates and persists to disk.
5. **Fleet**: Target bar selection = candidate only → **Connect** runs a probe
   (`QThreadPool`) → session gate → `NCC_TARGET_HOST` set while connected;
   `run_ncc*`/`follow_target` route through `remote.build_*_argv`; sidebar and
   badges follow the probe.
6. **System switch**: activation moves `/run/current-system` and atomically
   replaces `/run/ncc/generation` → watcher evaluates → soft (catalog/nav/
   document recreate) or hard (persist Activity → exec).

## Env contract (wrappers → Python)

| Variable | Set by | Read by |
|----------|--------|---------|
| `NCC_GUI_CATALOG` | cli-registry `ncc` wrapper (`launchGui`); `reload.refresh_catalog_env` on soft | `catalog.load_domains` |
| `NCC_HOST_POLICY` | cli-registry `ncc` wrapper (⚙ Safety / CLI parity JSON) | settings Safety tab, CLI parity |
| `NCC_GUI_FINGERPRINT` | `domain-gui.nix` (from `registerGuiPython fingerprint`) | `reload.profile_gui_fingerprint` |
| `NCC_EXPECTED_CONFIG_VERSION` | both wrappers (system-manager schema `currentVersion`) | `target_probe.EXPECTED_CONFIG_VERSION` |
| `NCC_PACKAGES_BIN` / `NCC_PACKAGES_CATALOG` | both wrappers (packages module) | packages page / `ncc-packages` CLI |
| `NCC_GUI_ICON` | wrappers (default: engine icon) | `branding.app_icon` |
| `QT_QPA_PLATFORM` | wrappers (default `xcb`) | Qt |
| peer env (`NCC_*_CATALOG`, …) | `registerGuiEnv` + payload `env` via `export-gui-envs.nix` | domain pages (never `nix-instantiate` in-page) |
| `NCC_TARGET_HOST` | `target_state.apply_env` — only while a Target is connected | `remote.target_from_env` |
| `NCC_GUI_RESUME_DOMAIN` | `reload.root_relaunch_argv` | `root.main` (`pop_resume_domain`) |
| `NCC_GUI_RELOAD_DEBUG` / `NCC_GUI_LOAD_DEBUG` / `NCC_GUI_LAYOUT_DEBUG` | user/dev | `reload` / `scaffold` / `widgets` debug logging |

## Tests and gates

`tests/gui/validate-gui-python.sh` (run by `tests/run-gates.sh`) executes the
GUI suite with the gui-engine `pythonEnv` (PySide6 resolution: `NCC_GUI_PYTHON`
→ deployed `ncc-gui` wrapper python → `nix-build tests/gui/python-env.nix` →
Qt tests skipped), forced `QT_QPA_PLATFORM=offscreen`.

| Invariant | Test |
|-----------|------|
| Symlink beats stale notify file | `tests/gui/test_reload_generation.py` — `GenerationSsotTests` |
| Hard on fingerprint change / soft on same fp + not stale / hard on same fp + stale / hard via symlink with stale notify | same file — `WatcherEvaluateTests` |
| Loaded modules from old store paths → stale | same file — `StaleProcessTests` |
| Declared payload fingerprint change = hard; staged data dirs never digested; generated page package stays soft; peer-named wrappers not scanned | same file — `PayloadChannelTests` (+ `FingerprintTests`, `CleanPathTests`) |
| Page-load contract + UI-thread budget | `tests/gui/test_page_load_states.py` |
| Hot paths (soft reload, chat switch) | `tests/gui/test_hot_path_perf.py` |
| Sidebar visibility rules | `tests/gui/test_nav_visibility.py` |
| Domain pages import / settings smoke | `tests/gui/test_domain_pages_smoke.py`, `test_settings_import_smoke.py` |

## Related docs

- [gui-design.md](./gui-design.md) — binding layout/chrome/document design (SSOT)
- [performance.md](./performance.md) — UI-thread rules, cache policy (SSOT)
- [page-load.md](./page-load.md) — page load + loading states (SSOT)
- [page-template.md](./page-template.md) — copy-paste page skeleton
- [roadmap.md](./roadmap.md) — domain page coverage + fleet Target overview
- [../README.md](../README.md) — kit quick reference