{ config, lib, pkgs, getModuleApi }:

let
  tuiEngine = (getModuleApi "tui-engine").fromConfig config;
  # Module root: ui/tui/default.nix -> ../.. -> cli-registry/ (vm/lock-manager pattern).
  # tui-engine consumes this as ${modulePath}/ui/tui/*.go (hasTuiFiles check +
  # Go source copy); the old ../../.. pointed at nixos/core/management/ — a
  # wrong-depth path that would misresolve once native TUI Go files exist.
  modulePath = ../..;

  rootTui = tuiEngine.domainTui.buildRootTui {
    name = "ncc";
    title = "🧭 NixOS Control Center";
    footer = "Enter domain: ncc <domain> • help: ncc help <command>";
    layout = null;
    inherit modulePath;
  };
in
{
  tuiScript = rootTui;
}
