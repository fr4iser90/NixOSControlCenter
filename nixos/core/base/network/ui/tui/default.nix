{ config, lib, pkgs, getModuleApi, getModuleConfig }:

let
  # Module root: ui/tui/default.nix -> ../.. -> <module>/ (vm/lock-manager pattern)
  moduleName = baseNameOf ../..; # core/base/network
  cfg = getModuleConfig moduleName;
  cliRegistry = getModuleApi "cli-registry";
  tuiEngine = (getModuleApi "tui-engine").fromConfig config;
  modulePath = ../..;

  networkTui = tuiEngine.domainTui.buildDomainTui {
    name = moduleName;
    title = "🌐 Network Manager";
    domain = moduleName;
    footer = "ncc ${moduleName} <action> • q to quit";
    extraInfo = "Network commands are not implemented yet.";
    # Stats pane renders only when this module ships ui/tui/*.go (tui-engine
    # buildDomainTui stubs modules without Go sources); values below are
    # eval-time module config, not live runtime state.
    statsContent = ''
Network:
- module enabled: ${toString (cfg.enable or true)}
- wifi management: ${if cfg.wifi.enable or true then "enabled" else "disabled"}
- wifi profiles: ${toString (builtins.length (builtins.attrNames (cfg.wifi.networks or {})))}
- firewall: ${if cfg.firewall.enable or true then "enabled" else "disabled"}
    '';
    commands = lib.filter (cmd: !(cmd.internal or false)) (cliRegistry.getCommandsByDomain config moduleName);
    layout = null;
    modulePath = modulePath;
  };
in
{
  tuiScript = networkTui;
}