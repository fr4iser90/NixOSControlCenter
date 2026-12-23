# Voice front-end service — the mic/wake-word daemon as a systemd USER service
# (PipeWire lives in the user session). Pattern: former voice-control config.nix
# / ssh-manager monitoring — wantedBy default.target, after graphical-session.
# The brain is NOT here: the daemon streams STT transcripts into the assistant
# agent runtime (voice/agent_bridge.py, harness per voice.agent.harness).
{ config, lib, pkgs, getModuleConfig, getModuleApi, getModuleMetadata, ... }:

with lib;

let
  moduleName = baseNameOf ./.;
  cfg = getModuleConfig moduleName;

  pkg = import ./package.nix {
    inherit pkgs lib cfg getModuleApi getModuleMetadata;
  };
in
{
  config = mkIf (cfg.voice.enable or false) {
    systemd.user.services.ncc-voice = {
      description = "NCC voice control daemon (assistant agent behind the mic)";
      wantedBy = [ "default.target" ];
      after = [ "graphical-session.target" ];
      serviceConfig = {
        ExecStart = "${pkg.nccVoiceDaemon}/bin/ncc-voice-daemon";
        Restart = "on-failure";
        RestartSec = 2;
        # The agent harness runs with the service cwd — home is the sane
        # default for voice commands ("zeig mir …", "mach …").
        WorkingDirectory = "%h";
      };
    };
  };
}