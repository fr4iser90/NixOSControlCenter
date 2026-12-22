{ config, lib, pkgs, systemConfig, getModuleConfig, getModuleApi, ... }:

with lib;

let
  moduleName = baseNameOf ./.;
  cfg = getModuleConfig moduleName;
  cliRegistry = getModuleApi "cli-registry";

  pkg = import ./package.nix {
    inherit pkgs lib cfg getModuleConfig;
  };

in
{
  config = mkIf (cfg.enable or false) (
    cliRegistry.registerCommandsFor "voice-control" [
      {
        name = "voice";
        domain = "voice";
        type = "manager";
        description = "Voice control (gateway STT → allowlisted action → TTS)";
        category = "specialized";
        script = "${pkg.nccVoice}/bin/ncc-voice";
        arguments = [ "status" "say" "listen" "transcribe" ];
        shortHelp = "voice - Voice control";
        longHelp = ''
          NCC Voice Control

          Usage:
            ncc voice status                 Daemon-, Gateway- und Aktions-Status
            ncc voice say TEXT               Text per TTS vorlesen
            ncc voice listen [--no-exec]     Aufnahme → Transkript → Aktion
            ncc voice transcribe             nur Aufnahme → Transkript

          Der Daemon (ncc-voice, User-Service) lauscht per Push-to-Talk auf einem
          Unix-Socket oder — mit wakeWord.engine = "openwakeword" — dauerhaft am
          Mikrofon. Aktionen laufen ausschließlich über die deklarative
          Allowlist (systemConfig ... voice-control ... actions); Voice-Texte
          landen nie in einer Kommandozeile.

          Gateway/Key werden von ncc-assistant geerbt (endpoint/apiKeyFile),
          sofern hier nicht überschrieben.
        '';
      }
    ]
  );
}