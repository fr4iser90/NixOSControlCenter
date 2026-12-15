# Stack container health watch — tray + desktop notifications (config wiring).
{ config, lib, pkgs, getModuleConfig, ... }:

let
  cfg = getModuleConfig "stack-manager";
  watch = cfg.watch or {};
  watchOn = (cfg.enable or false) && (watch.enable or false);

  healthWatcher = import ../components/health-watcher/default.nix {
    inherit pkgs lib;
    interval = watch.interval or "5m";
    notify = watch.notify or true;
    tray = watch.tray or true;
    hosts = watch.hosts or [ ];
    show = watch.show or "all";
  };
in {
  config = lib.mkIf watchOn healthWatcher.nixosConfig;
}