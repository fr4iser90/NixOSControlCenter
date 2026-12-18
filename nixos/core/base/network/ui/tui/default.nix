{ config, lib, pkgs, getModuleApi, getModuleConfig }:

let
  # Module root: ui/tui/default.nix -> ../.. -> core/base/network/
  # tui-engine consumes this as ${modulePath}/ui/tui/*.go (hasTuiFiles check +
  # Go source copy into the isolated tui-engine build).
  moduleName = baseNameOf ../..;
  cfg = getModuleConfig moduleName;
  tuiEngine = (getModuleApi "tui-engine").fromConfig config;
  modulePath = ../..;

  nmcli = "${pkgs.networkmanager}/bin/nmcli";
  jq = "${pkgs.jq}/bin/jq";

  # Fallback item so the picker is never empty/crashing when there is no WiFi
  # device or no networks in range (GetModulesFromNixFunction needs valid JSON).
  noNetworks = builtins.toJSON [ {
    name = "(no WiFi networks found)";
    description = "no WiFi device or no networks in range - press r to rescan";
    status = "info";
    category = "wifi";
    path = "";
    action = "";
    args = [ ];
    actions = [ ];
  } ];

  # Dynamic list: scan WiFi via nmcli and map each network to a ModuleItem with
  # a connect action + PSK prompt. The nmcli/jq scan logic mirrors the proven
  # `ncc network wifi scan --json` CLI path. jq is whitespace-tolerant, so the
  # program is safe inside a Nix ''-string (no python-heredoc dedent pitfalls);
  # `\n` stays a literal backslash-n for jq to interpret as a newline.
  listScript = pkgs.writeScript "ncc-network-tui-list" ''
    #!${pkgs.bash}/bin/bash
    NMCLI="${nmcli}"
    JQ="${jq}"
    FALLBACK='${noNetworks}'
    DEV="$("$NMCLI" -t -f DEVICE,TYPE device status 2>/dev/null | awk -F: '$2 == "wifi" { print $1; exit }')"
    if [ -z "$DEV" ]; then
      echo "$FALLBACK"
      exit 0
    fi
    OUT="$("$NMCLI" -t -f IN-USE,SSID,SIGNAL,SECURITY device wifi list ifname "$DEV" 2>/dev/null | "$JQ" -R -s -c '[ split("\n")[] | select(length > 0) | split(":") | select(length >= 2 and .[1] != "") | { name: .[1], description: ("signal " + (.[2] // "?") + "%, " + (if (.[3] // "") == "" then "open" else .[3] end) + (if .[0] == "*" then " (connected)" else "" end)), status: (if .[0] == "*" then "connected" else "available" end), category: "wifi", path: .[1], action: "connect", args: [], actions: [{ name: "connect", label: "Connect", args: [{ name: "psk", prompt: "WiFi password (WPA, 8-63 chars)", secret: true, default: "" }] }] } ]' 2>/dev/null)"
    if [ -z "$OUT" ] || [ "$OUT" = "[]" ]; then
      echo "$FALLBACK"
    else
      echo "$OUT"
    fi
  '';

  filterScript = pkgs.writeScript "ncc-network-tui-filter" ''
    #!${pkgs.bash}/bin/bash
    cat << 'EOF'
    Domain: network
    WiFi picker - select a network, enter to connect
    EOF
  '';

  detailsScript = pkgs.writeScript "ncc-network-tui-details" ''
    #!${pkgs.bash}/bin/bash
    cat << 'EOF'
    Connect to the selected WiFi network.

    - enter : connect (prompts for the WPA password)
    - r     : rescan for networks
    - q     : quit

    connect/forget need root -> run:  sudo ncc network --tui
    open networks -> use the CLI:     ncc network wifi connect <SSID>
    EOF
  '';

  actionsScript = pkgs.writeScript "ncc-network-tui-actions" ''
    #!${pkgs.bash}/bin/bash
    cat << 'EOF'
    enter - connect to selected WiFi
    r     - rescan networks
    q     - quit
    EOF
  '';

  statsScript = pkgs.writeScript "ncc-network-tui-stats" ''
    #!${pkgs.bash}/bin/bash
    cat << 'EOF'
    WiFi picker (headless)
    - wifi management: ${if cfg.wifi.enable or true then "enabled" else "disabled"}
    - saved profiles: ${toString (builtins.length (builtins.attrNames (cfg.wifi.networks or { })))}
    - connect needs root: sudo ncc network --tui
    EOF
  '';

  networkTui = tuiEngine.createTuiScript {
    name = moduleName;
    title = "🌐 Network — WiFi Picker";
    getList = listScript;
    getFilter = filterScript;
    getDetails = detailsScript;
    getActions = actionsScript;
    getStats = statsScript;
    footer = "enter connect • r rescan • q quit • connect needs root (sudo)";
    # {name} (SSID) and {arg:psk} are quoted: both routinely contain spaces.
    # The framework substitutes literally (no escaping), so a single quote
    # inside an SSID/password remains an edge case — spaces are the common one.
    actionCmd = "ncc network wifi connect '{name}' --psk '{arg:psk}'";
    layout = "fzf";
    staticMenu = false;
    modulePath = modulePath;
  };
in
{
  tuiScript = networkTui;
}