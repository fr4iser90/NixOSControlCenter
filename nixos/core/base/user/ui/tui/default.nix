{ config, lib, pkgs, getModuleApi, getModuleConfig }:

let
  # Module root: ui/tui/default.nix -> ../.. -> <module>/ (vm/lock-manager pattern)
  moduleName = baseNameOf ../..; # core/base/user
  cfg = getModuleConfig moduleName;
  cliRegistry = getModuleApi "cli-registry";
  tuiEngine = (getModuleApi "tui-engine").fromConfig config;
  modulePath = ../..;

  # Users = attr entries in the module config (same definition as config.nix;
  # non-attr entries like enable/_version drop out).
  userNames = builtins.attrNames (lib.filterAttrs (_: v: builtins.isAttrs v) cfg);

  userTui = tuiEngine.domainTui.buildDomainTui {
    name = moduleName;
    title = "👤 User Manager";
    domain = moduleName;
    footer = "ncc ${moduleName} <action> • q to quit";
    extraInfo = "User commands are not implemented yet.";
    # Stats pane renders only when this module ships ui/tui/*.go (tui-engine
    # buildDomainTui stubs modules without Go sources); values below are
    # eval-time module config, not live runtime state.
    statsContent = ''
Users:
- module enabled: ${toString (cfg.enable or true)}
- configured users: ${if userNames == [] then "(none)" else builtins.concatStringsSep ", " userNames}
    '';
    commands = lib.filter (cmd: !(cmd.internal or false)) (cliRegistry.getCommandsByDomain config moduleName);
    layout = null;
    modulePath = modulePath;
  };
in
{
  tuiScript = userTui;
}