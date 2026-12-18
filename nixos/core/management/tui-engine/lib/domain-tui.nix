{ config, lib, pkgs, createTuiScript, getModuleApi }:

let
  # Peers only via getModuleApi — never import ../../other-module/api.nix
  cliRegistry = getModuleApi "cli-registry";
  tuiEngine = { inherit createTuiScript; };

  toItem = cmd: {
    name = cmd.name;
    description = cmd.description or cmd.shortHelp or "";
    status = if (cmd.parent or null) != null then "subcommand" else "command";
    category = cmd.category or cmd.domain or "general";
    path = cmd.parent or cmd.domain or cmd.name;
  };

  buildListScript = { name, items }:
    pkgs.writeScript "ncc-${name}-tui-list" ''
      #!${pkgs.bash}/bin/bash
      cat << 'EOF'
      ${builtins.toJSON items}
      EOF
    '';

  buildTextScript = { name, content }:
    pkgs.writeScript "ncc-${name}-tui-text" ''
      #!${pkgs.bash}/bin/bash
      cat << 'EOF'
      ${content}
      EOF
    '';

  buildDomainTui = { name, title, domain, footer, extraInfo, statsContent, commands, layout, modulePath }:
    let
      # Path+string concat, NOT string interpolation: "${modulePath}/…" turns a
      # path into its /nix/store form, which builtins.pathExists then tries to
      # realize and errors on.
      hasTuiFiles = builtins.pathExists (modulePath + "/ui/tui/model.go") ||
                    builtins.pathExists (modulePath + "/ui/tui/view.go") ||
                    builtins.pathExists (modulePath + "/ui/tui/update.go");
    in
      if hasTuiFiles then
        let
          items = map toItem commands;
          listScript = buildListScript { inherit name items; };
          filterScript = buildTextScript { name = "${name}-filter"; content = "Domain: ${domain}\nCommands: ${toString (builtins.length items)}"; };
          detailsScript = buildTextScript { name = "${name}-details"; content = ''
Use:
  ncc ${domain} <action>

${extraInfo}
''; };
          actionsScript = buildTextScript { name = "${name}-actions"; content = "Enter: run ncc ${domain} {name}"; };
          statsScript = buildTextScript { name = "${name}-stats"; content = if statsContent != null then statsContent else ""; };
        in
          tuiEngine.createTuiScript {
            inherit name title modulePath layout footer;
            getList = listScript;
            getFilter = filterScript;
            getDetails = detailsScript;
            getActions = actionsScript;
            getStats = statsScript;
            actionCmd = "ncc ${domain} {name}";
            staticMenu = false;
          }
      else
        pkgs.writeScriptBin "ncc-${name}-tui" ''
          #!${pkgs.bash}/bin/bash
          echo "This module has no TUI implementation."
          exit 1
        '';

  buildRootTui = { name, title, footer, layout, modulePath }:
    let
      # Path+string concat, NOT string interpolation: "${modulePath}/…" turns a
      # path into its /nix/store form, which builtins.pathExists then tries to
      # realize and errors on.
      hasTuiFiles = builtins.pathExists (modulePath + "/ui/tui/model.go") ||
                    builtins.pathExists (modulePath + "/ui/tui/view.go") ||
                    builtins.pathExists (modulePath + "/ui/tui/update.go");
    in
      if hasTuiFiles then
        let
          domains = cliRegistry.getDomains config;
          items = map (domain: {
            name = domain;
            description = "Manage ${domain} domain";
            status = "domain";
            category = domain;
            path = domain;
          }) domains;
          listScript = buildListScript { inherit name items; };
          filterScript = buildTextScript { name = "${name}-filter"; content = "Domains: ${toString (builtins.length items)}"; };
          detailsScript = buildTextScript { name = "${name}-details"; content = ''
Use:
  ncc <domain>

Select a domain in the menu to see available commands.
''; };
          actionsScript = buildTextScript { name = "${name}-actions"; content = "Enter: open ncc {name}"; };
        in
          tuiEngine.createTuiScript {
            inherit name title modulePath layout footer;
            getList = listScript;
            getFilter = filterScript;
            getDetails = detailsScript;
            getActions = actionsScript;
            getStats = null;
            actionCmd = "ncc {name}";
            staticMenu = false;
          }
      else
        pkgs.writeScriptBin "ncc-${name}-tui" ''
          #!${pkgs.bash}/bin/bash
          echo "This module has no TUI implementation."
          exit 1
        '';
in {
  inherit buildDomainTui buildRootTui;
}
