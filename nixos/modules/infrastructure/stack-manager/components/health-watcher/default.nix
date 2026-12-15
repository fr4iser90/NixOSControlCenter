{ pkgs, lib
, interval
, notify
, tray
, hosts
, show
}:

let
  python =
    if tray
    then pkgs.python3.withPackages (ps: [ ps.pyside6 ])
    else pkgs.python3;
  watchPy = ./watch.py;
  watchScript = pkgs.writeScriptBin "ncc-stacks-health-watch" ''
    #!${pkgs.bash}/bin/bash
    set -euo pipefail
    # NixOS gives user units only a minimal reproducible PATH (coreutils/grep/…);
    # put the Docker CLI (polling) and the system profile (ncc for the tray's
    # "open Stacks GUI") on PATH explicitly, else docker resolves to ENOENT and
    # every poll reports a false daemon-down.
    export PATH=${pkgs.docker}/bin:/run/current-system/sw/bin:$PATH
    export NCC_NOTIFY_SEND=${lib.escapeShellArg "${pkgs.libnotify}/bin/notify-send"}
    export NCC_STACK_HEALTH_CONFIG=/etc/ncc/stack-health-watch.json
    exec ${python}/bin/python3 ${watchPy} "$@"
  '';
  settings = {
    enable = true;
    inherit interval notify tray hosts show;
  };
in {
  inherit watchScript;

  nixosConfig = {
    environment.systemPackages = [
      watchScript
      pkgs.libnotify
    ];

    environment.etc."ncc/stack-health-watch.json".text = builtins.toJSON settings;

    # Same desktop-start pattern as the system update watch: the user manager
    # starts this unit. It reads the Wayland or X11 socket when WAYLAND_DISPLAY
    # and DISPLAY are unset.
    systemd.user.services.ncc-stacks-health-watch = {
      description = "NCC stack container health watch (Docker health, tray, notifications)";
      wantedBy = [ "default.target" ];
      after = [ "graphical-session.target" ];
      serviceConfig = {
        Type = "simple";
        ExecStart = "${watchScript}/bin/ncc-stacks-health-watch";
        Restart = "on-failure";
        RestartSec = "30s";
      };
    };
  };
}