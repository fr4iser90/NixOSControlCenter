{ config, lib, pkgs, systemConfig, getModuleConfig, getModuleApi, getModuleMetadata, ... }:

with lib;

let
  moduleName = baseNameOf ./. ;        # "system-manager"
  parentName = baseNameOf ../.;        # "management"
  grandparentName = baseNameOf ../../.; # "core"
  configPath = "${grandparentName}.${parentName}.${moduleName}";

  # Core modules use config.* (chicken-egg problem with systemConfig)
  cfg = config.${configPath};

  # For components: pass configPath; they MUST read via
  # lib.attrByPath (lib.splitString "." configPath) {} systemConfig
  # or getModuleConfig — NEVER systemConfig.${configPath}
  versionChecker = import ../module-manager/handlers/module-version-check.nix { inherit config lib; };
  checkVersions = import ./scripts/check-versions.nix { inherit config lib pkgs getModuleApi; };
  updateModules = import ./scripts/update-modules.nix { inherit config lib pkgs getModuleApi; };
  
  # Scripts are imported below (template-compliant)

  # Import scripts (template-compliant)
  enableDesktopScript = import ./scripts/enable-desktop.nix { inherit config lib pkgs systemConfig getModuleConfig getModuleApi; };
  updateDesktopConfig = import ./scripts/update-desktop-config.nix { inherit config lib pkgs systemConfig; };
  allowUnfreeScript = import ./scripts/allow-unfree.nix { inherit pkgs getModuleApi; };
  hostPolicyScript = import ./scripts/host-policy.nix { inherit pkgs getModuleApi; };
  systemStatusScript = import ./scripts/ncc-system-status.nix {
    inherit pkgs getModuleMetadata;
  };
  storeGcScripts = import ./scripts/ncc-store-gc.nix { inherit pkgs getModuleApi; };
  
  # Import config migration and validation
  # CLI APIs - elegant registration
  formatter = getModuleApi "cli-formatter";
  cliRegistry = getModuleApi "cli-registry";
  tuiOn = (getModuleApi "tui-engine").isEnabled getModuleConfig;
  tuiOff = (getModuleApi "tui-engine").disabledHint;
  systemTui =
    if tuiOn
    then (import ./ui/tui/domain.nix { inherit config lib pkgs getModuleApi; }).tuiScript
    else null;
  systemGui = (import ./gui/default.nix {
    inherit pkgs lib getModuleApi getModuleMetadata config;
  }).nccSystemGui;
  guiOn = (getModuleApi "gui-engine").isEnabled getModuleConfig;
  guiOff = (getModuleApi "gui-engine").disabledHint;

  systemEntry = pkgs.writeShellScriptBin "ncc-system-entry" ''
    set -euo pipefail
    _ui=""
    _args=()
    for _a in "$@"; do
      case "$_a" in
        --gui) _ui=gui ;;
        --tui) _ui=tui ;;
        gui|tui) echo "Use: ncc system --$_a" >&2; exit 2 ;;
        *) _args+=("$_a") ;;
      esac
    done
    set -- "''${_args[@]}"

    case "''${1:-}" in
      "")
        case "$_ui" in
          gui) ${if guiOn then ''exec ${systemGui}/bin/ncc-system-gui'' else guiOff} ;;
          tui)
            ${if tuiOn then ''exec ${systemTui}/bin/ncc-system-tui'' else tuiOff}
            ;;
          *)
            cat <<EOF
ncc system — System management (CLI)

Usage:
  ncc system                 Help
  ncc system --gui           System GUI
  ncc system --tui           TUI (if enabled)
  ncc system <verb> …
EOF
            ;;
        esac
        ;;
      help|-h|--help) exec "$0" ;;
      *)
        echo "Use: ncc system [--gui|--tui] | ncc system <verb>" >&2
        exit 1
        ;;
    esac
  '';

  # System Checks Scripts (converted from component)
  postbuildCheckScript = import ./components/system-checks/scripts/postbuild-checks.nix { inherit config lib pkgs systemConfig getModuleConfig getModuleApi; };
  prebuildCheckScript = import ./components/system-checks/scripts/prebuild-checks.nix { inherit config lib pkgs systemConfig getModuleConfig getModuleApi; };
  remoteInstallGateMod = import ./components/system-checks/scripts/remote-install-gate.nix { inherit pkgs getModuleApi; };

  # System Logging Scripts (converted from component)
  systemReportScript = import ./components/system-logging/scripts/system-report.nix { inherit config lib pkgs systemConfig getModuleConfig getModuleApi; };

  # System Update Handler (converted from component)
  systemUpdateHandler = import ./handlers/system-update.nix {
    inherit config lib pkgs systemConfig getModuleConfig getModuleApi getModuleMetadata cliRegistry;
  };
  systemUpdateMainScript = systemUpdateHandler.systemUpdateMainScript;
  # Handler returns real NixOS options (activationScripts, extra systemPackages) merged
  # with `// { inherit systemUpdateMainScript; }`. Previously only the script path was
  # used for CLI registration — the rest was dropped, so no activation scripts ever ran.
  systemUpdateNixosConfig = lib.removeAttrs systemUpdateHandler [ "systemUpdateMainScript" ];

  backupHelpersForMigration = config.${configPath}.api.backupHelpers or (import ./lib/backup-helpers.nix { inherit pkgs lib; });
  configMigration = import ./components/config-migration/default.nix {
    inherit config pkgs lib systemConfig getModuleApi getModuleMetadata configPath;
    backupHelpers = backupHelpersForMigration;
  };
  configValidator = import ./validators/config-validator.nix { inherit pkgs lib; };
in {
  config = lib.mkMerge [
    systemUpdateNixosConfig
    (cliRegistry.registerGuiDomain "system" {
      label = "System";
      description = "Update, rebuild, and system health";
      enabled = true;
      group = "core";
    })
    (cliRegistry.registerGuiPage "system" ./ui/gui)
    {
      environment.systemPackages =
        [ checkVersions.checkVersionsScript
          updateModules.updateModulesScript
          configMigration.migration.migrateSystemConfig
          configMigration.configLayout
          configValidator.validateSystemConfig
          enableDesktopScript
          updateDesktopConfig
          allowUnfreeScript
          systemStatusScript
          storeGcScripts.storeStatusScript
          storeGcScripts.gcScript
        ] ++ lib.optionals (cfg.components.configMigration.enable or false) [
          configMigration.check.configCheck
          configMigration.validator.validateSystemConfig
        ];
    }
    (cliRegistry.registerCommandsFor "system-manager" (
      [
      # Domain launcher
      {
        name = "system";
        domain = "system";
        description = "System management (GUI)";
        category = "system";
        script = "${systemEntry}/bin/ncc-system-entry";
        arguments = [];
        type = "manager";
        shortHelp = "system - System Manager (GUI)";
        longHelp = ''
          ncc system              GUI
          ncc system tui          Terminal TUI (if enabled)
          ncc system update|build|report|…
        '';
      }
      ]
      ++ lib.optionals tuiOn [
      {
        name = "tui";
        domain = "system";
        parent = "system";
        description = "System manager TUI";
        category = "system";
        script = "${systemTui}/bin/ncc-system-tui";
        type = "manager";
        shortHelp = "tui - System TUI";
        longHelp = "ncc system tui";
      }
      ]
      ++ [
      {
        name = "status";
        domain = "system";
        parent = "system";
        description = "Show system-manager overview (layout, systemType, configVersion)";
        category = "system";
        script = "${systemStatusScript}/bin/ncc-system-status";
        arguments = [ "--json" ];
        shortHelp = "status - System config overview";
        longHelp = ''
          Read core.management.system-manager via the config facade
          (monolith or split). Used by the System GUI status panel.

          Examples:
            ncc system status
            ncc system status --json
        '';
      }
      {
        name = "store-status";
        domain = "system";
        parent = "system";
        description = "Nix store size, generations, and optional GC preview";
        category = "system";
        script = "${storeGcScripts.storeStatusScript}/bin/ncc-store-status";
        arguments = [ "--json" ];
        shortHelp = "store-status - Nix store health";
        longHelp = ''
          Show /nix disk usage and system generations. GC dead-path scan is
          opt-in (--with-gc) because it can take many minutes on large stores
          (nix-store --gc --print-dead).

          Examples:
            ncc system store-status
            ncc system store-status --json
            ncc system store-status --json --with-gc
        '';
      }
      {
        name = "gc";
        domain = "system";
        parent = "system";
        description = "Nix store garbage collection (dry-run or run)";
        category = "system";
        script = "${storeGcScripts.gcScript}/bin/ncc-gc";
        arguments = [ "--dry-run" "--run" "--optimise" ];
        requiresSudo = true;
        shortHelp = "gc - Nix store garbage collection";
        longHelp = ''
          Preview or run nix-collect-garbage on the store.

          Examples:
            ncc system gc                  # dry-run (default)
            ncc system gc --dry-run
            sudo ncc system gc --run
            sudo ncc system gc --run --optimise
        '';
      }
      {
        name = "allow-unfree";
        domain = "system";
        parent = "system";
        description = "Enable allowUnfree in systemConfig (needed for zoom, steam, …)";
        category = "system";
        script = "${allowUnfreeScript}/bin/ncc-allow-unfree";
        arguments = [ "--rebuild" ];
        shortHelp = "allow-unfree - Enable nixpkgs allowUnfree";
        longHelp = ''
          Set core.management.system-manager.allowUnfree = true via the config facade.

          New NCC installs default to true. If an older config has false (or the
          flag is missing while unfree packages are installed), builds fail with
          "unfree license". Use this command instead of editing by hand.

          Examples:
            sudo ncc system allow-unfree
            sudo ncc system allow-unfree --rebuild
        '';
      }
      {
        name = "host-policy";
        domain = "system";
        parent = "system";
        description = "Set dangerousIgnore / autoBuild host policy in systemConfig";
        category = "system";
        script = "${hostPolicyScript}/bin/ncc-host-policy";
        arguments = [
          "--dangerous-ignore=true"
          "--auto-build=true"
          "--rebuild"
        ];
        requiresSudo = true;
        dangerous = true;
        shortHelp = "host-policy - Confirm / auto-build host policy";
        longHelp = ''
          Write host safety policy into systemConfig (facade):
            nixos-control-center.dangerousIgnore
            system-manager.autoBuild

          Examples:
            sudo ncc system host-policy --dangerous-ignore=true --auto-build=true
            sudo ncc system host-policy --dangerous-ignore=true --auto-build=true --rebuild
        '';
      }
      # Subcommand: check-versions
      {
        name = "check-versions";
        domain = "system";
        parent = "system";
        description = "Check module versions for Core and Features and update status";
        category = "system";
        script = "${checkVersions.checkVersionsScript}/bin/ncc-check-module-versions";
        arguments = [];
        dependencies = [ "nix" ];
        shortHelp = "check-versions - Check module versions";
          longHelp = ''
            Check the version status of all modules (Core and Features):
            - Installed: Current version on the system
            - Available: Latest version in code (Git)
            - Stable: Stable version (if different from available)
            - Status: Update availability and migration support
            
            Shows both Core modules (systemConfig.*) and optional modules (modules.*).
          '';
        }
      # Subcommand: update-modules
      {
        name = "update-modules";
        domain = "system";
        parent = "system";
        description = "Update modules with automatic migration support";
        category = "system";
        script = "${updateModules.updateModulesScript}/bin/ncc-update-modules";
        arguments = [
          "--module"
          "--dry-run"
          "--auto"
        ];
        dependencies = [ "nix" ];
        shortHelp = "update-modules - Update modules";
        longHelp = ''
          Update features to their latest versions:
          - --module=name: Update specific module only
          - --dry-run: Show what would be updated without making changes
          - --auto: Skip confirmation prompts
          
          Features with automatic migration will be updated automatically.
          Features without migration will show a warning.
        '';
      }
      # Subcommand: migrate-config
      {
        name = "migrate-config";
        domain = "system";
        parent = "system";
        description = "Migrate configuration schema version (v0→v2)";
        category = "system";
        script = "${configMigration.migration.migrateSystemConfig}/bin/ncc-migrate-config";
        arguments = [];
        dependencies = [ "nix" ];
        shortHelp = "migrate-config - Migrate config schema version (v0→v2)";
        longHelp = ''
          Migrates system configuration across schema versions (v0 → v1 → v2).

          v2 layouts (after migration):
            monolith  /etc/nixos/systemConfig.nix   (default)
            split     /etc/nixos/systemConfig/**/config.nix

          For layout switches use:
            ncc system config-layout convert --to monolith|split

          Creates backups under /var/backup/nixos/ automatically.
        '';
      }
      # Subcommand: migrate (Kurzform für v0→v1 Migration)
      {
        name = "migrate";
        domain = "system";
        parent = "system";
        description = "Migrate configuration schema version (alias for migrate-config)";
        category = "system";
        script = "${configMigration.migration.migrateSystemConfig}/bin/ncc-migrate-config";
        arguments = [];
        dependencies = [ "nix" ];
        shortHelp = "migrate - Alias for migrate-config (schema versions)";
        longHelp = ''
          Shortcut for ncc system migrate-config.
          Migrates schema versions (v0→v1→v2). For monolith↔split use config-layout.
        '';
      }
      # Subcommand: config-layout (v2 dual layout)
      {
        name = "config-layout";
        domain = "system";
        parent = "system";
        description = "Detect or convert systemConfig layout (monolith ↔ split)";
        category = "system";
        script = "${configMigration.configLayout}/bin/ncc-config-layout";
        arguments = [ "detect" "convert" "--to" "--force" ];
        dependencies = [ "nix" "jq" ];
        requiresSudo = true;
        shortHelp = "config-layout - Detect/convert monolith ↔ split";
        longHelp = ''
          Dual-layout management for systemConfig (schema v2):

            ncc system config-layout detect
            ncc system config-layout convert --to monolith
            ncc system config-layout convert --to split [--force]

          Layouts:
            monolith  /etc/nixos/systemConfig.nix (nested attrset, default)
            split     /etc/nixos/systemConfig/**/config.nix

          Convert backs up under /var/backup/nixos/, then keeps only the target layout.
          Also available as: ncc-config-layout
        '';
      }
      # Subcommand: validate-config
      {
        name = "validate-config";
        domain = "system";
        parent = "system";
        description = "Validate systemConfig (monolith or split)";
        category = "system";
        script = "${configValidator.validateSystemConfig}/bin/ncc-validate-config";
        arguments = [];
        dependencies = [ "nix" ];
        shortHelp = "validate-config - Validate systemConfig (monolith|split)";
        longHelp = ''
          Validates the active layout SSOT (via config-facade):

            monolith  /etc/nixos/systemConfig.nix
            split     /etc/nixos/systemConfig/**/config.nix

          Checks:
          - Config present and Nix syntax
          - Detected schema version vs current
          - Required fields (e.g. configVersion)
          - No leftover legacy /etc/nixos/configs/

          Exit codes:
          - 0: All checks passed
          - 1: Errors or warnings found

          Tip: ncc system config-layout detect
        '';
      }
      ]))
    # System Checks Commands (enabled by default in core, but configurable)
    (lib.mkIf (cfg.enableChecks != false)
      (cliRegistry.registerCommandsFor "system-checks" [
        # Subcommand: build
        {
          name = "build";
          domain = "system";
          parent = "system";
          description = "Build and activate NixOS configuration with safety checks";
          category = "system";
          script = "${prebuildCheckScript}/bin/build";
          arguments = ["switch" "boot" "test" "build"];
          dependencies = [ "nix" ];
          shortHelp = "build - Build with preflight checks";
          longHelp = ''
            Build and activate NixOS configuration with preflight safety checks

            Commands:
              switch    Build and activate configuration
              boot      Build boot configuration
              test      Test configuration
              build     Build only

            Options:
              --force     Skip safety checks
              --verbose   Show preflight details (detected vs configured)
          '';
        }
        {
          name = "remote-install-gate";
          domain = "system";
          parent = "system";
          internal = true;
          description = "Remote install gate on this machine (prebuild checks + rebuild)";
          category = "system";
          script = "${remoteInstallGateMod.remoteInstallGate}/bin/ncc-remote-install-gate";
          shortHelp = "remote-install-gate - Target-side install gate (SSOT checks)";
          longHelp = ''
            Runs on the Target after Host synced tree + systemConfig.
            Orchestrates prebuild-check-* (NCC_PREFLIGHT_MODE=compare for hardware),
            migrate-config, flake-extras, and nixos-rebuild.

            Host GUI typically pipes each check script via push_tree instead
            (first install before ncc exists on Target).
          '';
          requiresSudo = true;
        }
      ]))
    # System Logging Commands (converted from component - always enabled in core)
    (cliRegistry.registerCommandsFor "system-logging" [
      # Subcommand: report
      {
        name = "report";
        domain = "system";
        parent = "system";
        script = "${systemReportScript.script}/bin/ncc-log-system-report";
        category = "system";
        description = "Generate system report with configured collectors";
        shortHelp = "report - Generate system report";
        longHelp = ''
          Generate a comprehensive system report using configured collectors.

          Examples:
            ncc system report                    # Generate default report
            ncc system report --level debug      # Generate debug report
            ncc system report --list-collectors  # List available collectors
            ncc system report --enable profile   # Enable specific collector
        '';
      }
    ])
    # System Update Commands (converted from component - always enabled in core)
    (cliRegistry.registerCommandsFor "system-update" [
      # Subcommand: update
      {
        name = "update";
        domain = "system";
        parent = "system";
        script = "${systemUpdateMainScript}/bin/ncc-system-update-main";
        category = "system";
        description = "Update NixOS configuration from repository";
        shortHelp = "update - Update NixOS configuration";
        longHelp = ''
          Update NixOS configuration from repository with automatic migration support.

          Options:
            --yes, -y, --auto    Skip all confirmation prompts (dangerous warning, build prompt)
            --local              Automatically select local directory update (option 2)
            --remote             Automatically select remote repository update (option 1)
            --channels           Automatically select channel update (option 3)
            --source-dir PATH    Local tree to copy from (with --local; GUI / scripts)
            --branch NAME        Git branch for --remote (default: main when --yes)
            --with-channels      Legacy: pin bumps happen in the repo now; guidance shown instead
            --auto-build         Automatically build and switch after update
            --verbose, -v        Show verbose output during update
            --force-migration    Force migration even if versions match
            --force-update       Force update even if versions match
            --drop-flake-extras  Discard host-only flake extras (rare; destructive)
                                 (--allow-flake-extras is an alias)
            --dry-run, -d        Validate only: config check + migration preview + merged flake
                                 (no writes; no sudo needed with --dry-run)
            --cleanup            Remove modules that no longer exist in source

          Examples:
            # Interactive update (default)
            ncc system update

            # Validate before touching the machine (recommended)
            ncc system update --dry-run --local --source-dir /path/to/nixos
            ncc system update --dry-run -v --local --source-dir /path/to/nixos

            # Fully automated local update with rebuild
            sudo ncc system update --yes --local --auto-build

            # Local update from a configured path (system-manager.localSourceDir)
            sudo ncc system update -y --local --source-dir /path/to/nixos --auto-build

            # Local update + rebuild (channel guidance shown when the repo lags GitHub)
            sudo ncc system update --yes --local --auto-build

            # Remote update (branch defaults to main with --yes)
            sudo ncc system update --yes --remote --branch main --auto-build

            # Channel update only
            sudo ncc system update --yes --channels

          Note: Real update needs root. Prefer --dry-run first. Host flake extras stay merged by default.
          Preview file: /tmp/ncc-flake-update-preview.nix. Prompt is only "Continue update?".
        '';
        # Script enforces root except --dry-run; wrapper skips sudo when --dry-run is present.
        requiresSudo = true;
      }
    ])
  ];
}