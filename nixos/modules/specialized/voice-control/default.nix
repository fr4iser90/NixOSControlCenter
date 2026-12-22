{ config, lib, pkgs, systemConfig, getModuleConfig, getModuleApi, ... }:

with lib;

let
  moduleName = baseNameOf ./. ;

  cfg = getModuleConfig moduleName;

in {
  _module.metadata = {
    role = "optional";
    name = "voice-control";
    description = "Voice control: wake word / push-to-talk → STT → allowlisted action → TTS";
    category = "specialized";
    subcategory = "ai";
    stability = "beta";
    version = "1.0.0";
  };

  imports = [
    ./options.nix
  ] ++ (if (cfg.enable or false) then [
    ./commands.nix
    ./config.nix
  ] else []);
}