# Builds the voice-control runtime: Python env (audio deps, optional
# openWakeWord), staged daemon sources, and the CLI/daemon wrappers with all
# configuration baked in as environment (NCC_VOICE_*).
#
# Security model: actions are declarative argv lists; voice text never reaches
# a command line. Binary paths are absolute store paths because systemd user
# units run with a minimal PATH.
{ pkgs, lib, cfg, getModuleConfig }:

let
  assistantCfg = getModuleConfig "ncc-assistant";

  # Gateway endpoint/key default to the ncc-assistant configuration — the
  # ai.fr4iser.com gateway is set up once, voice-control overrides only if asked.
  endpoint =
    if cfg.endpoint != null then cfg.endpoint
    else assistantCfg.endpoint or "http://localhost:11434/v1";
  apiKeyFile =
    if cfg.apiKeyFile != null then cfg.apiKeyFile
    else assistantCfg.apiKeyFile or null;
  apiHeaderName =
    if cfg.apiHeaderName != null then cfg.apiHeaderName
    else assistantCfg.apiHeaderName or null;

  # Tool binaries for built-in actions — absolute paths, never PATH lookups.
  toolPkgs = with pkgs; [
    libnotify # notify-send
    wireplumber # wpctl
    pipewire # pw-play
    systemd # systemd-run, systemctl
  ];
  toolPath = lib.makeBinPath toolPkgs;

  # openWakeWord is not in nixpkgs (measured 2026-12: openwakeword and
  # tflite-runtime absent); v0.6.0 builds from GitHub with the ONNX inference
  # path — tflite-runtime is sed'd out of setup.py (probe: nix build green).
  # The ONNX feature models (melspectrogram + embedding) ship in neither the
  # GitHub tarball nor the 60 KB PyPI wheel, but AudioFeatures(onnx) resolves
  # them package-relative — and the store is read-only, so the runtime
  # download_models() cannot fix it there. Bake the official release-v0.5.1
  # assets in (hash-pinned; Model-init + predict verified 2026-12-23).
  # Wake-word models still come from wakeWord.modelFile or the runtime
  # download into the user cache on first run.
  owwFeatureModels = {
    melspectrogram = pkgs.fetchurl {
      url = "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/melspectrogram.onnx";
      hash = "sha256-uisOD4t7h1NposicsTNg/1O6xDbyiVzO2fR5+mXrF28=";
    };
    embedding = pkgs.fetchurl {
      url = "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/embedding_model.onnx";
      hash = "sha256-cNFkKQwdCV0dTuFJvF4AVDJQpzFrWfMdBWz/e9MHXB8=";
    };
  };

  openwakewordPkg = pythonEnv.pkgs.buildPythonPackage rec {
    pname = "openwakeword";
    version = "0.6.0";
    format = "pyproject";

    src = pkgs.fetchFromGitHub {
      owner = "dscripka";
      repo = "openWakeWord";
      rev = "v0.6.0";
      hash = "sha256-QsXV9REAHdP0Y0fVZuU+Gt9+gcPMB60bc3DOMDYuaDM=";
    };

    nativeBuildInputs = [
      pythonEnv.pkgs.setuptools
      pythonEnv.pkgs.wheel
    ];

    postPatch = ''
      sed -i "/tflite-runtime/d" setup.py
    '';

    # setuptools wheels only carry .py files (no package_data for .onnx), so
    # copying into the source tree in postPatch never reaches the install —
    # the feature models must land in site-packages after the wheel install.
    postInstall = ''
      sp=$(find "$out" -maxdepth 5 -type d -path "*site-packages/openwakeword" | head -1)
      test -n "$sp"
      mkdir -p "$sp/resources/models"
      cp ${owwFeatureModels.melspectrogram} "$sp/resources/models/melspectrogram.onnx"
      cp ${owwFeatureModels.embedding} "$sp/resources/models/embedding_model.onnx"
    '';

    propagatedBuildInputs = [
      pythonEnv.pkgs.onnxruntime
      pythonEnv.pkgs.numpy
      pythonEnv.pkgs.scipy
      pythonEnv.pkgs.scikit-learn
      pythonEnv.pkgs.requests
      pythonEnv.pkgs.tqdm
    ];

    doCheck = false;
    pythonImportsCheck = [ "openwakeword" ];

    meta = {
      description = "openWakeWord wake-word detection (ONNX path)";
      license = pkgs.lib.licenses.asl20;
      platforms = pkgs.lib.platforms.linux;
    };
  };

  pythonEnv = pkgs.python3.withPackages (
    ps:
      with ps;
      [
        sounddevice
        webrtcvad
        numpy
      ]
      ++ lib.optionals (cfg.wakeWord.engine == "openwakeword") [ openwakewordPkg ]
  );

  # Stage the daemon sources. __pycache__/*.pyc are stripped at staging time —
  # a path value copies everything in the directory and .gitignore is not
  # consulted, so bytecode junk must never ride into the store (or into a
  # later `system-update --local` copy).
  src = pkgs.runCommand "ncc-voice-src" { } ''
    mkdir -p $out/lib
    cp -r ${./voice} $out/lib/voice
    find $out/lib/voice \( -name '__pycache__' -o -name '*.pyc' \) -exec rm -rf {} + 2>/dev/null || true
  '';

  actionsJson = pkgs.writeText "ncc-voice-actions.json" (
    builtins.toJSON (
      map (a: {
        inherit (a) name phrases argv;
        description = a.description or "";
      }) cfg.actions
    )
  );

  envLines =
    lib.concatStringsSep "\n"
      (
        [
          ''export NCC_VOICE_ENDPOINT="${endpoint}"''
          ''export NCC_VOICE_LANGUAGE="${cfg.language}"''
          ''export NCC_VOICE_STT_MODEL="${cfg.stt.model}"''
          ''export NCC_VOICE_STT_PATH="${cfg.stt.path}"''
          ''export NCC_VOICE_STT_TIMEOUT="${toString cfg.stt.timeout}"''
          ''export NCC_VOICE_TTS_MODEL="${cfg.tts.model}"''
          ''export NCC_VOICE_TTS_VOICE="${cfg.tts.voice}"''
          ''export NCC_VOICE_TTS_PATH="${cfg.tts.path}"''
          ''export NCC_VOICE_TTS_PLAYBACK="${cfg.tts.playback}"''
          ''export NCC_VOICE_WAKEWORD_ENGINE="${cfg.wakeWord.engine}"''
          ''export NCC_VOICE_WAKEWORD_MODEL="${cfg.wakeWord.model}"''
          ''export NCC_VOICE_WAKEWORD_SENSITIVITY="${toString cfg.wakeWord.sensitivity}"''
          ''export NCC_VOICE_VAD_AGGRESSIVENESS="${toString cfg.vad.aggressiveness}"''
          ''export NCC_VOICE_VAD_SILENCE_MS="${toString cfg.vad.silenceMs}"''
          ''export NCC_VOICE_VAD_MAX_SECONDS="${toString cfg.vad.maxSeconds}"''
          ''export NCC_VOICE_ACTIONS_FILE="${actionsJson}"''
          ''export NCC_VOICE_BIN_NOTIFY_SEND="${lib.getExe' pkgs.libnotify "notify-send"}"''
          ''export NCC_VOICE_BIN_WPCTL="${lib.getExe' pkgs.wireplumber "wpctl"}"''
          ''export NCC_VOICE_BIN_SYSTEMD_RUN="${lib.getExe' pkgs.systemd "systemd-run"}"''
          ''export NCC_VOICE_BIN_SYSTEMCTL="${lib.getExe' pkgs.systemd "systemctl"}"''
          ''export NCC_VOICE_BIN_PW_PLAY="${lib.getExe' pkgs.pipewire "pw-play"}"''
          ''export PATH="${toolPath}:${lib.makeBinPath cfg.extraPackages}:''${PATH}"''
        ]
        ++ lib.optionals (apiKeyFile != null) [
          ''export NCC_VOICE_API_KEY_FILE="${apiKeyFile}"''
        ]
        ++ lib.optionals (apiHeaderName != null) [
          ''export NCC_VOICE_API_HEADER_NAME="${apiHeaderName}"''
        ]
        ++ lib.optionals (cfg.wakeWord.modelFile != null) [
          ''export NCC_VOICE_WAKEWORD_MODEL_FILE="${cfg.wakeWord.modelFile}"''
        ]
        ++ lib.optionals (cfg.tts.responseFormat != null) [
          ''export NCC_VOICE_TTS_RESPONSE_FORMAT="${cfg.tts.responseFormat}"''
        ]
      );

  nccVoice = pkgs.writeShellScriptBin "ncc-voice" ''
    set -euo pipefail
    ${envLines}
    export PYTHONPATH="${src}/lib''${PYTHONPATH:+:$PYTHONPATH}"
    exec ${pythonEnv}/bin/python -m voice "$@"
  '';

  nccVoiceDaemon = pkgs.writeShellScriptBin "ncc-voice-daemon" ''
    set -euo pipefail
    ${envLines}
    # notify-send/wpctl need the session bus; the user manager exports
    # XDG_RUNTIME_DIR but not always the dbus address.
    export DBUS_SESSION_BUS_ADDRESS="''${DBUS_SESSION_BUS_ADDRESS:-unix:path=''${XDG_RUNTIME_DIR}/bus}"
    export PYTHONPATH="${src}/lib''${PYTHONPATH:+:$PYTHONPATH}"
    exec ${pythonEnv}/bin/python -m voice.daemon
  '';

in
{
  inherit pythonEnv src actionsJson;
  nccVoice = nccVoice;
  nccVoiceDaemon = nccVoiceDaemon;
  packages = [ nccVoice nccVoiceDaemon ];
}