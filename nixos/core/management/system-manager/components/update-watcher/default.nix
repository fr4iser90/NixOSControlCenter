{ pkgs, lib, getModuleApi
, repoUrl
, branch
, localSourceDir
, autoBuild
, checkAtStartup
, checkInterval
, checkGithub
, notify
, tray
}:

let
  check = import ./check.nix {
    inherit pkgs lib getModuleApi repoUrl branch localSourceDir;
  };
  python =
    if tray
    then pkgs.python3.withPackages (ps: [ ps.pyside6 ])
    else pkgs.python3;
  watchPy = ./watch.py;
  watchScript = pkgs.writeScriptBin "ncc-update-watch" ''
    #!${pkgs.bash}/bin/bash
    set -euo pipefail
    export NCC_UPDATE_CHECK=${lib.escapeShellArg "${check.checkScript}/bin/ncc-update-check"}
    export NCC_NOTIFY_SEND=${lib.escapeShellArg "${pkgs.libnotify}/bin/notify-send"}
    export NCC_WATCH_CONFIG=/etc/ncc/update-watch.json
    exec ${python}/bin/python3 ${watchPy} "$@"
  '';
  settings = {
    enable = true;
    inherit checkAtStartup checkInterval checkGithub notify tray
      repoUrl branch localSourceDir autoBuild;
  };
in {
  checkScript = check.checkScript;
  inherit watchScript;

  nixosConfig = {
    environment.systemPackages = [
      watchScript
      pkgs.libnotify
    ];

    environment.etc."ncc/update-watch.json".text = builtins.toJSON settings;

    # The user manager starts this unit. This Hyprland config does not activate
    # graphical-session.target. The process reads the Wayland or X11 socket
    # when WAYLAND_DISPLAY and DISPLAY are unset.
    systemd.user.services.ncc-update-watch = {
      description = "NCC system-update watch (public Git repo ahead of this PC)";
      wantedBy = [ "default.target" ];
      after = [ "graphical-session.target" ];
      serviceConfig = {
        Type = "simple";
        ExecStart = "${watchScript}/bin/ncc-update-watch";
        Restart = "on-failure";
        RestartSec = "30s";
      };
    };
  };
}
