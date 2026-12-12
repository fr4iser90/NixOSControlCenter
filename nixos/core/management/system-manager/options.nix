{ lib, pkgs, getCurrentModuleMetadata, ... }:

let
  # ALTE getCurrentModuleMetadata verwenden (repariert)
  metadata = getCurrentModuleMetadata ./.;  # ← Jetzt korrekt!
  configPath = metadata.configPath;

  # Import helpers
  backupHelpersValue = import ./lib/backup-helpers.nix { inherit pkgs lib; };

  # API definition - always available (like cli-formatter.api)
  apiValue = backupHelpersValue;
in
{
  imports = [
    # Legacy hyphenated name in older systemConfig trees
    (lib.mkRenamedOptionModule [ configPath "auto-build" ] [ configPath "autoBuild" ])
  ];

  options.${configPath} = {
    _version = lib.mkOption {
      type = lib.types.str;
      default = "1.0.0";
      internal = true;
      description = "System manager module version";
    };
    # Version-Info ist immer verfügbar (Core)
    enableVersionChecker = lib.mkOption {
      type = lib.types.bool;
      default = true;  # Immer an
      description = "Enable version checking (always available in Core)";
    };

    # Release-Notify / Deprecation-Warnungen (Core)
    enableDeprecationWarnings = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Enable NixOS release warnings (gates channel-manager notify timer when enableNotify is true)";
    };

    # Legacy flag — update tools (update-channels / system update) are always registered
    enableUpdates = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Legacy option (unused). Channel/update tools are always available via ncc system update-channels / check-release";
    };

    # System Checks Component (converted from submodule)
    enableChecks = lib.mkOption {
      type = lib.types.bool;
      default = true;  # Standardmäßig aktiviert
      description = "Enable system health checks component";
    };

    # After `ncc system update`: build+switch without the y/n prompt (host policy).
    # Per-run override: --auto-build. Distinct from nixos-control-center.dangerousIgnore.
    autoBuild = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Automatically build and switch after `ncc system update` (skips the build y/n prompt).
        Set in systemConfig under system-manager. CLI flag: --auto-build.
      '';
    };

    localSourceDir = lib.mkOption {
      type = lib.types.str;
      default = "";
      example = "/path/to/nixos";
      description = ''
        Default Host NixOS tree for `ncc system update --local` (same as `--source-dir`).
        Empty = use `/etc/nixos` when present, otherwise interactive selection.
      '';
    };

    # API for other modules - always available
    api = lib.mkOption {
      type = lib.types.attrs;
      default = apiValue;
      internal = true;
      description = "System manager API for other modules (config helpers, backup helpers, etc.)";
    };

    # Config Migration Component
    components.configMigration = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = false;  # Optional component, rarely needed after v0→v1 migration
        description = "Enable config migration tools (schema-based migration from v0 to v1)";
      };
    };

    # Channel / release awareness
    components.channelManager = {
      enableNotify = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Periodic systemd timer that notifies when a newer NixOS stable release is available (also requires enableDeprecationWarnings)";
      };
      checkInterval = lib.mkOption {
        type = lib.types.str;
        default = "weekly";
        description = "systemd OnCalendar expression for ncc-release-check (e.g. weekly, daily, *-*-01 10:00:00)";
      };
    };

    # Desktop start / schedule: public Git repo has commits this PC does not.
    # No GitHub account. NixOS YY.MM is ncc system check-release, not this watch.
    components.updateWatcher = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "When the desktop starts and on a schedule, check whether the public Git repo has commits this PC does not, then notify";
      };
      checkAtStartup = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Check when the desktop starts";
      };
      checkInterval = lib.mkOption {
        type = lib.types.str;
        default = "daily";
        example = "09:00";
        description = ''
          Repeat interval for the system-update watch.
          hourly, daily, weekly, off, or a local time HH:MM.
          off still checks at desktop start when checkAtStartup is true.
        '';
      };
      checkGithub = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Compare the installed NCC revision with the public Git branch tip. No account";
      };
      notify = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Desktop notification when the public Git repo has commits this PC does not";
      };
      repoUrl = lib.mkOption {
        type = lib.types.str;
        default = "https://github.com/fr4iser90/NixOSControlCenter.git";
        description = "Git repository the watch compares against";
      };
      branch = lib.mkOption {
        type = lib.types.str;
        default = "main";
        description = ''
          Branch to watch. system update records the installed branch in
          /var/lib/ncc/source-rev; that stamp is used only when it matches
          this branch.
        '';
      };
      tray.enable = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Tray icon when a NixOS update is available for the channel this PC uses. Hidden while up to date. Without a tray, checks still notify in the background";
      };
    };
  };

  # API is now defined generically above via configPath
}
