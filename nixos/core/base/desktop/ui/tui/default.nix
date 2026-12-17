{ config, lib, pkgs, getModuleApi, getModuleConfig }:

let
  # Module root: ui/tui/default.nix -> ../.. -> <module>/ (vm/lock-manager pattern)
  moduleName = baseNameOf ../..; # core/base/desktop
  cfg = getModuleConfig moduleName;
  cliRegistry = getModuleApi "cli-registry";
  tuiEngine = (getModuleApi "tui-engine").fromConfig config;
  modulePath = ../..;

  desktopTui = tuiEngine.domainTui.buildDomainTui {
    name = moduleName;
    title = "🖥️ Desktop Manager";
    domain = moduleName;
    footer = "ncc ${moduleName} <action> • q to quit";
    extraInfo = "Desktop commands are not implemented yet.";
    # Stats pane renders only when this module ships ui/tui/*.go (tui-engine
    # buildDomainTui stubs modules without Go sources); values below are
    # eval-time module config, not live runtime state.
    statsContent = ''
Desktop:
- module enabled: ${toString (cfg.enable or true)}
- environment: ${cfg.environment or "plasma"}
- display manager: ${cfg.display.manager or "sddm"}
- display server: ${cfg.display.server or "wayland"}
    '';
    commands = lib.filter (cmd: !(cmd.internal or false)) (cliRegistry.getCommandsByDomain config moduleName);
    layout = null;
    modulePath = modulePath;
  };
in
{
  tuiScript = desktopTui;
}