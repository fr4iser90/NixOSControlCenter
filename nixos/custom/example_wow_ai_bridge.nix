# WoW AI bridge driven by Qwen Code against ai.example.com (or any OpenAI-compatible gateway).
#
# Auth/model for Qwen live in ~/.qwen/settings.json (already supports chat/coder aliases).
# Optional mirror env: ~/.config/wow-ai/env (WOW_AI_AGENT / WOW_AI_MODEL) — never commit secrets.
#
# Once after rebuild:
#   wow-ai-setup-env
#   wow-ai-models          # lists gateway models (needs OPENAI_API_KEY in env)
#   wow-ai                 # start bridge (uses `qwen` from PATH)
#
# Autostart: systemctl --user enable --now wow-ai-bridge.service
#
# No Codex. No local Responses proxy.
{ pkgs, lib, ... }:

let
  node = pkgs.nodejs_22 or pkgs.nodejs;

  x11Libs = lib.makeLibraryPath [
    pkgs.libx11
    pkgs.libxext
    pkgs.libxcb
  ];

  binPath = lib.makeBinPath [
    node
    pkgs.python3
    pkgs.coreutils
    pkgs.curl
    pkgs.wmctrl
    pkgs.procps
    pkgs.gnugrep
    pkgs.gawk
  ];

  defaultUpstream = "https://ai.example.com/v1";

  setAgentPy = pkgs.writeText "wow-ai-set-agent.py" ''
    import json, os, sys
    from pathlib import Path
    home = Path(os.environ.get("WOW_AI_HOME") or (Path.home() / "Documents/Git/wow-ai"))
    p = home / "bridge/config.json"
    if not p.is_file():
        sys.exit(0)
    agent = sys.argv[1] if len(sys.argv) > 1 else "qwen"
    c = json.loads(p.read_text())
    c["agent"] = agent
    block = c.setdefault("agents", {}).setdefault("qwen", {})
    for cand in ("/run/current-system/sw/bin/qwen", str(Path.home() / ".local/bin/qwen")):
        if Path(cand).exists():
            block["path"] = cand
            break
    block["model"] = os.environ.get("WOW_AI_MODEL", block.get("model") or "chat")
    block.setdefault("permissionMode", "acceptEdits")
    # Qwen 0.23+: WebFetch always asks under "auto" (egress); headless needs yolo
    # or host rules like WebFetch(www.wowhead.com). Bare "web_fetch" is not enough.
    block["approvalMode"] = "yolo"
    block.setdefault("authType", "openai")
    block["allowedTools"] = [
      "WebFetch",
      "WebFetch(*)",
      "web_fetch",
      "WebSearch",
      "web_search",
      "glob",
      "Glob",
    ]
    # Do not force maxToolCalls=0 — Qwen aborts with exit 55 on the first tool_use.
    block.pop("maxToolCalls", None)
    p.write_text(json.dumps(c, indent=2) + "\n")
    print("Set bridge agent=%s path=%s model=%s in %s" % (agent, block.get("path", ""), block.get("model"), p))
  '';

  envTemplate = pkgs.writeText "wow-ai-env.template" ''
    # WoW AI — chmod 600, never commit
    # Qwen auth for the gateway usually lives in ~/.qwen/settings.json.
    # Point WOW_AI_HOME at your fork (e.g. ~/Documents/Git/wow-ai).
    OPENAI_BASE_URL=https://ai.example.com/v1
    OPENAI_API_KEY=gw__PASTE_YOUR_KEY_HERE
    WOW_AI_HOME=/home/REPLACE/Documents/Git/wow-ai
    WOW_AI_AGENT=qwen
    WOW_AI_MODEL=chat
  '';

  loadEnv = ''
    set -euo pipefail
    export PATH="$HOME/.local/bin:${binPath}:''${PATH}"
    export LD_LIBRARY_PATH="${x11Libs}''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    export NPM_CONFIG_PREFIX="''${NPM_CONFIG_PREFIX:-$HOME/.local}"
    export QWEN_CODE_SUPPRESS_YOLO_WARNING=1
    ENV_DIR="$HOME/.config/wow-ai"
    ENV_FILE="$ENV_DIR/env"
    if [[ -f "$ENV_FILE" ]]; then
      set -a
      # shellcheck disable=SC1090
      source "$ENV_FILE"
      set +a
    fi
    export WOW_AI_MODEL="''${WOW_AI_MODEL:-chat}"
    export WOW_AI_AGENT="''${WOW_AI_AGENT:-qwen}"
    WOW_AI_HOME="''${WOW_AI_HOME:-$HOME/Documents/Git/wow-ai}"
    export WOW_AI_HOME
    if [[ -z "''${DISPLAY:-}" ]]; then
      export DISPLAY=:0
    fi
    ${pkgs.python3}/bin/python3 ${setAgentPy} "''${WOW_AI_AGENT}"
  '';

  ensureProject = ''
    if [[ ! -f "$WOW_AI_HOME/package.json" ]]; then
      echo "wow-ai: missing $WOW_AI_HOME/package.json (set WOW_AI_HOME=…)" >&2
      exit 1
    fi
    if ! command -v qwen >/dev/null 2>&1; then
      echo "wow-ai: qwen CLI not on PATH (install qwen-code / enable system package)" >&2
      exit 1
    fi
    cd "$WOW_AI_HOME"
  '';

  wowAiSetupEnv = pkgs.writeShellScriptBin "wow-ai-setup-env" (
    loadEnv
    + ''
      mkdir -p "$ENV_DIR"
      chmod 700 "$ENV_DIR"
      if [[ ! -f "$ENV_FILE" ]]; then
        cp ${envTemplate} "$ENV_FILE"
        chmod 600 "$ENV_FILE"
        echo "Created $ENV_FILE — paste gateway key if you use wow-ai-models"
      else
        echo "Exists: $ENV_FILE"
      fi
      echo "Qwen settings: ~/.qwen/settings.json (auth + model aliases)"
      echo "Next: wow-ai"
    ''
  );

  wowAiModels = pkgs.writeShellScriptBin "wow-ai-models" (
    loadEnv
    + ''
      UP="${defaultUpstream}"
      KEY=""
      if [[ -f "$ENV_FILE" ]]; then
        UP="$(grep -E '^OPENAI_BASE_URL=' "$ENV_FILE" | head -1 | cut -d= -f2- | tr -d '"' || true)"
        KEY="$(grep -E '^OPENAI_API_KEY=' "$ENV_FILE" | head -1 | cut -d= -f2- | tr -d '"' || true)"
      fi
      UP="''${UP:-${defaultUpstream}}"
      if [[ -z "$KEY" || "$KEY" == gw__PASTE_YOUR_KEY_HERE ]]; then
        echo "Set OPENAI_API_KEY in $ENV_FILE first (or use ~/.qwen/settings.json for qwen)" >&2
        exit 1
      fi
      echo "GET $UP/models"
      ${pkgs.curl}/bin/curl -sS -H "X-Api-Key: $KEY" "$UP/models"
      echo
    ''
  );

  wowAiPurgeCodex = pkgs.writeShellScriptBin "wow-ai-purge-codex" ''
    set -euo pipefail
    echo "Removing Codex CLI installs (npm user prefix + common bins)…"
    rm -f "$HOME/.local/bin/codex" "$HOME/.local/bin/codex.cmd" 2>/dev/null || true
    rm -rf "$HOME/.local/lib/node_modules/@openai/codex" 2>/dev/null || true
    if command -v npm >/dev/null 2>&1; then
      npm uninstall -g --prefix "$HOME/.local" @openai/codex 2>/dev/null || true
    fi
    echo "Optional: remove ~/.codex (Codex home). Not deleting automatically."
    echo "Done. Bridge agent should be qwen (wow-ai / config.json)."
  '';

  wowAi = pkgs.writeShellScriptBin "wow-ai" (
    loadEnv
    + ensureProject
    + ''
      echo "wow-ai: agent=$WOW_AI_AGENT model=$WOW_AI_MODEL qwen=$(command -v qwen)"
      exec ${node}/bin/npm start "$@"
    ''
  );

  wowAiProbe = pkgs.writeShellScriptBin "wow-ai-probe" (
    loadEnv
    + ensureProject
    + ''
      exec ${node}/bin/npm run probe "$@"
    ''
  );

  wowAiWindows = pkgs.writeShellScriptBin "wow-ai-windows" (
    loadEnv
    + ensureProject
    + ''
      echo "DISPLAY=$DISPLAY agent=$WOW_AI_AGENT"
      ${pkgs.wmctrl}/bin/wmctrl -lx || true
    ''
  );

  desktop = pkgs.makeDesktopItem {
    name = "wow-ai-bridge";
    desktopName = "WoW AI Bridge";
    comment = "WoW AI + Qwen Code (ai.example.com)";
    exec = "${wowAi}/bin/wow-ai";
    terminal = true;
    categories = [ "Game" "Utility" ];
  };
in
{
  environment.localBinInPath = true;

  environment.systemPackages = [
    wowAi
    wowAiProbe
    wowAiWindows
    wowAiSetupEnv
    wowAiModels
    wowAiPurgeCodex
    desktop
    node
    pkgs.python3
    pkgs.curl
    pkgs.wmctrl
    pkgs.libx11
  ] ++ lib.optional (pkgs ? qwen) pkgs.qwen;

  systemd.user.services.wow-ai-bridge = {
    description = "WoW AI bridge (Qwen Code)";
    after = [ "graphical-session.target" ];
    partOf = [ "graphical-session.target" ];
    serviceConfig = {
      Type = "simple";
      # Must match WOW_AI_HOME in ~/.config/wow-ai/env (fork path).
      WorkingDirectory = "%h/Documents/Git/wow-ai";
      ExecStart = "${wowAi}/bin/wow-ai";
      Restart = "on-failure";
      RestartSec = "5";
      Environment = [
        "DISPLAY=:0"
        "QWEN_CODE_SUPPRESS_YOLO_WARNING=1"
      ];
      EnvironmentFile = "-%h/.config/wow-ai/env";
    };
  };
}
