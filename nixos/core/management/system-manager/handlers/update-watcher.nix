{ config, lib, pkgs, getModuleConfig, getModuleApi, ... }:

let
  cliRegistry = getModuleApi "cli-registry";
  sm = getModuleConfig "system-manager";
  watch = sm.components.updateWatcher or {};
  trayCfg = watch.tray or {};
  enable = watch.enable or true;
  repoUrl = watch.repoUrl or "https://github.com/fr4iser90/NixOSControlCenter.git";
  branch = watch.branch or "main";
  localSourceDir = sm.localSourceDir or "";
  autoBuild = sm.autoBuild or false;
  checkAtStartup = watch.checkAtStartup or true;
  checkInterval = watch.checkInterval or "daily";
  checkGithub = watch.checkGithub or true;
  notify = watch.notify or true;
  tray = trayCfg.enable or true;

  watcher = import ../components/update-watcher/default.nix {
    inherit pkgs lib getModuleApi repoUrl branch localSourceDir autoBuild
      checkAtStartup checkInterval checkGithub notify tray;
  };
in {
  config = lib.mkMerge [
    {
      environment.systemPackages = [ watcher.checkScript ];
    }

    (lib.mkIf enable watcher.nixosConfig)

    (cliRegistry.registerCommandsFor "update-watcher" [
      {
        name = "update-check";
        domain = "system";
        parent = "system";
        description = "Check whether the public Git repo has commits this PC does not";
        category = "system";
        script = "${watcher.checkScript}/bin/ncc-update-check";
        arguments = [
          "--quiet"
          "--json"
          "--branch"
          "--repo"
          "--skip-github"
        ];
        dependencies = [ "git" "curl" "jq" ];
        shortHelp = "update-check - public Git repo ahead of this PC";
        longHelp = ''
          Compares the installed NCC revision (/var/lib/ncc/source-rev, written
          by system update) with the public Git branch tip.
          No GitHub account. This does not look for a new NixOS release
          (25.05, 26.05, …). That is: ncc system check-release.

          Before a revision is recorded, a git checkout on the same branch
          is used (localSourceDir, then /etc/nixos).

          Exit codes:
            0  - repo matches this PC (or not yet tracked)
            10 - GitHub is strictly ahead, or the histories diverged
            1  - the branch tip could not be read, or the compare did not say which side is ahead

          Options:
            --quiet         Suppress human-readable output
            --json          Machine-readable JSON summary
            --branch NAME   Branch to watch (default from host config)
            --repo URL      Repository URL
            --skip-github   Skip the repository comparison
        '';
      }
      {
        name = "update-watch";
        domain = "system";
        parent = "system";
        description = "Tray or background check for a newer public Git revision";
        category = "system";
        script = "${watcher.watchScript}/bin/ncc-update-watch";
        arguments = [];
        dependencies = [ "git" "curl" "jq" ];
        shortHelp = "update-watch - Tray / background update watch";
        longHelp = ''
          Foreground entry for the user service started when the desktop
          starts, if system-manager.components.updateWatcher.enable is true.

          The tray icon appears when a NixOS update is available for the
          channel this PC already uses (Stable, Development, or Experimental).
          It stays hidden while NixOS is up to date. Update now runs a system
          update for that channel. It does not switch release numbers
          (25.05, 26.05). That is ncc system check-release.

          Per-user overrides: ~/.config/ncc/update-watch.json
          Host defaults:      /etc/ncc/update-watch.json
        '';
      }
    ])
  ];
}
