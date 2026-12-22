{ config, lib, pkgs, getModuleConfig, getModuleApi, ... }:

with lib;

let
  moduleName = baseNameOf ./. ;
  cfg = getModuleConfig moduleName;

  pkg = import ./package.nix {
    inherit pkgs lib cfg getModuleConfig;
  };

in
{
  config = mkIf (cfg.enable or false) {
    # Daemon as a user service (mic + PipeWire live in the user session).
    # Pattern: ssh-manager monitoring.nix — wantedBy default.target, after
    # graphical-session.target. The wrapper bakes absolute tool paths and the
    # session-bus address (user units have a minimal PATH).
    systemd.user.services.ncc-voice = {
      Description = "NCC voice control daemon";
      wantedBy = [ "default.target" ];
      after = [ "graphical-session.target" ];
      serviceConfig = {
        ExecStart = "${pkg.nccVoiceDaemon}/bin/ncc-voice-daemon";
        Restart = "on-failure";
        RestartSec = 2;
      };
    };
  };
}