{
  # Core module - always active (no enable option)
  # System manager is essential for system management operations
  
  # Core system configuration
  configVersion = "2.1";
  # layout: "monolith" (systemConfig.nix) | "split" (systemConfig/**/config.nix)
  layout = "monolith";
  systemType = "desktop";
  system.channel = "stable";
  # system.platform: install / migrate / prebuild-check-platform / system-update
  # write from live uname. Flake also reads hardware-configuration.nix (pure; no --impure).
  # Nix Config
  allowUnfree = true;
  # Host policy: skip build y/n after system update and run build+switch
  autoBuild = false;
  localSourceDir = "";
  # Desktop start + schedule: public Git repo ahead of this PC. No GitHub account.
  # NixOS YY.MM is ncc system check-release, not this watch.
  # Per-user overrides (no rebuild): ~/.config/ncc/update-watch.json
  components.updateWatcher = {
    enable = true;
    checkAtStartup = true;
    checkInterval = "daily"; # hourly | daily | weekly | off | HH:MM
    checkGithub = true;
    notify = true;
    tray.enable = true;
    repoUrl = "https://github.com/fr4iser90/NixOSControlCenter.git";
    branch = "main";
  };
  # Modules are managed via systemConfig (monolith nested attrs or split leaf files).
  # Each module has its own 'enable' option
}
